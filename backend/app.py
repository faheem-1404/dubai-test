import json
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analysis_tools import difference, extract
from .assistant import draft_question
from .demo import FIXTURES, make_pdf
from .engine import compare
from .migrations import migrate
from .synthetic_project import seed_al_safa_project
from .v2_router import router as v2_router

DATA = Path(os.environ.get('PLOTLINE_DATA', Path(__file__).parent / 'data')).resolve()
ROLES = {'baseline', 'revised', 'road', 'utility', 'supporting', 'reply'}
MAX_BYTES = 20 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat()


def _resolve_dir(data_dir: Path | str | None = None) -> Path:
    return Path(data_dir).resolve() if data_dir is not None else Path(DATA).resolve()


def get_app_data_dir(request: Request) -> Path:
    st = request.app.state
    explicit = getattr(st, 'explicit_data_dir', None)
    if explicit is not None:
        return Path(explicit).resolve()
    runtime = getattr(st, 'runtime_data_dir', None)
    if runtime is not None:
        return Path(runtime).resolve()
    return Path(DATA).resolve()


@contextmanager
def database(data_dir: Path | str | None = None):
    d_dir = _resolve_dir(data_dir)
    d_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(d_dir / 'plotline.sqlite3')
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def audit(db, project, action, detail):
    db.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?)', (uuid.uuid4().hex, project, action, detail, now()))


def require_project(db, project):
    if not db.execute('SELECT id FROM projects WHERE id=?', (project,)).fetchone():
        raise HTTPException(404, 'Project not found.')


def read_documents(db, project):
    rows = db.execute('SELECT * FROM documents WHERE project_id=? ORDER BY created_at', (project,)).fetchall()
    return [{**dict(row), 'pages': json.loads(row['pages'])} for row in rows]


def store_document(db, project, name, role, content, data_dir: Path | str | None = None):
    d_dir = _resolve_dir(data_dir)
    doc_id = uuid.uuid4().hex
    try:
        with pymupdf.open(stream=content, filetype='pdf') as pdf:
            if pdf.is_encrypted or pdf.page_count == 0 or pdf.page_count > 200:
                raise ValueError('Use an unencrypted PDF with 1 to 200 pages.')
            extracted = [extract(page) for page in pdf]
            pages = [text for text, method in extracted]
    except Exception as error:
        raise HTTPException(422, 'PDF could not be read. Use an unencrypted PDF with 1 to 200 pages.') from error
    if role in ('baseline', 'revised') and db.execute('SELECT id FROM documents WHERE project_id=? AND role=?', (project, role)).fetchone():
        raise HTTPException(409, f'This project already has a {role} plan. Create a new project for another comparison.')
    (d_dir / f'{doc_id}.pdf').write_bytes(content)
    db.execute('INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)', (doc_id, project, name[:180], role, json.dumps(pages), now()))
    audit(db, project, 'Document added', f'{name} · {role}')
    for number, (_, method) in enumerate(extracted, 1):
        if method != "pdf":
            audit(db, project, "Page extraction", f"{name}, page {number}: {method}")
    return doc_id


def fixtures_enabled(directory):
    return os.environ.get("PLOTLINE_TEST_FIXTURES") == "1" and Path(directory).resolve() != (Path(__file__).parent / "data").resolve()


def initialize(data_dir: Path | str | None = None):
    d_dir = _resolve_dir(data_dir)
    d_dir.mkdir(parents=True, exist_ok=True)
    with database(d_dir) as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT, location TEXT, demo INTEGER, created_at TEXT, analysis TEXT);
        CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, project_id TEXT, name TEXT, role TEXT, pages TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS findings (id TEXT PRIMARY KEY, project_id TEXT, finding_key TEXT, payload TEXT, status TEXT, reply_id TEXT, note TEXT, updated_at TEXT, UNIQUE(project_id, finding_key));
        CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, project_id TEXT, action TEXT, detail TEXT, created_at TEXT);
        ''')
        migrate(db)
        db.execute("CREATE TABLE IF NOT EXISTS project_visibility (project_id TEXT PRIMARY KEY, state TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS project_records (id TEXT PRIMARY KEY, project_id TEXT, kind TEXT, payload TEXT, updated_at TEXT)")
        db.executescript("""
        CREATE TRIGGER IF NOT EXISTS review_on_revision_change
        AFTER UPDATE OF active_revision_id ON v2_projects
        WHEN COALESCE(OLD.active_revision_id,'')<>COALESCE(NEW.active_revision_id,'')
        BEGIN
          INSERT INTO v2_audit_events(id,project_id,event_type,actor,detail,metadata,created_at)
          SELECT lower(hex(randomblob(16))),NEW.id,'revision_reassessment','system',
            'Revision changed. Review '||json_extract(payload,'$.title'),
            json_object('record',id,'revision_id',NEW.active_revision_id),strftime('%Y-%m-%dT%H:%M:%fZ','now')
          FROM project_records WHERE project_id=NEW.id AND json_extract(payload,'$.status') IN ('Resolved','Confirmed');
          UPDATE v2_conditions SET verification_state='pending_review',evidence_status='insufficient_evidence'
          WHERE project_id=NEW.id AND id IN (SELECT id FROM project_records WHERE project_id=NEW.id
            AND kind='requirement' AND json_extract(payload,'$.status')='Confirmed');
          UPDATE project_records SET payload=json_set(payload,'$.status',CASE kind WHEN 'issue' THEN 'Reopened'
            ELSE 'Reassessment required' END,'$.reviewRevision',NEW.active_revision_id),
            updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
          WHERE project_id=NEW.id AND kind IN ('issue','requirement') AND json_extract(payload,'$.status') IN ('Resolved','Confirmed');
        END;
        """)
        if not fixtures_enabled(d_dir):
            return
        seed_al_safa_project(db, d_dir)
        if not db.execute('SELECT id FROM projects LIMIT 1').fetchone():
            project = uuid.uuid4().hex
            db.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?)', (project, 'Al Safa Residences', 'Dubai · Fictional project', 1, now(), '{}'))
            audit(db, project, 'Sample project created', 'All project data and drawings are fictional.')
            for role, title, lines, side in FIXTURES:
                path = d_dir / 'sample-temp.pdf'
                make_pdf(path, title, lines, side)
                store_document(db, project, title + '.pdf', role, path.read_bytes(), data_dir=d_dir)
                path.unlink()
            run_review(db, project)


def run_review(db, project):
    try:
        result = compare(read_documents(db, project))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    for finding in result['findings']:
        # Idempotent reruns preserve human decisions, never auto-clear existing findings.
        db.execute('INSERT OR IGNORE INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (uuid.uuid4().hex, project, finding['key'], json.dumps(finding), 'open', None, '', now()))
    summary = {k: v for k, v in result.items() if k != 'findings'}
    summary['reviewed_at'] = now()
    db.execute('UPDATE projects SET analysis=? WHERE id=?', (json.dumps(summary), project))
    audit(db, project, 'Review completed', f"{len(result['findings'])} potential mismatches identified by text rules; human review required.")
    return summary


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    location: str = Field(default='Dubai', max_length=120)


class Decision(BaseModel):
    status: Literal['open', 'resolved']
    reply_id: str | None = None
    note: str = Field(min_length=8, max_length=2000)
    confirmed: bool = False


def create_app(data_dir: Path | str | None = None, provider_policy: Any | None = None) -> FastAPI:
    """Create an isolated Plotline FastAPI application instance with its own storage directory and provider policy."""
    from .ai_provider import provider_policy_scope

    @asynccontextmanager
    async def instance_lifespan(instance: FastAPI):
        active_dir = Path(instance.state.explicit_data_dir).resolve() if instance.state.explicit_data_dir is not None else Path(DATA).resolve()
        instance.state.runtime_data_dir = active_dir
        initialize(active_dir)
        yield

    instance = FastAPI(title='Plotline API', version='0.2.0', lifespan=instance_lifespan)
    instance.state.explicit_data_dir = Path(data_dir).resolve() if data_dir is not None else None
    instance.state.runtime_data_dir = None
    instance.state.provider_policy = provider_policy

    @instance.middleware('http')
    async def local_origin(request: Request, call_next):
        origin = request.headers.get('origin')
        host = request.headers.get('host', '')
        same_origin = bool(host and origin in (f'https://{host}', f'http://{host}'))
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and origin and not same_origin and origin != os.environ.get('PLOTLINE_WEB_ORIGIN') and origin not in ('http://127.0.0.1:5173', 'http://localhost:5173', 'http://127.0.0.1:8000', 'http://localhost:8000', 'http://127.0.0.1:8001'):
            return JSONResponse({'detail': 'This local prototype accepts requests from its own interface only.'}, 403)
        if instance.state.provider_policy is not None:
            with provider_policy_scope(instance.state.provider_policy):
                return await call_next(request)
        return await call_next(request)

    @instance.get('/api/projects')
    def list_projects(request: Request):
        with database(get_app_data_dir(request)) as db:
            return [dict(row) for row in db.execute('SELECT id,name,location,demo,created_at FROM projects WHERE demo=0 OR ? ORDER BY created_at', (fixtures_enabled(get_app_data_dir(request)),))]

    @instance.post('/api/projects', status_code=201)
    def new_project(body: NewProject, request: Request):
        if not body.name.strip():
            raise HTTPException(422, 'Enter a project name.')
        project = uuid.uuid4().hex
        with database(get_app_data_dir(request)) as db:
            db.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?)', (project, body.name.strip(), body.location, 0, now(), '{}'))
            audit(db, project, 'Project created', body.name.strip())
        return {'id': project}

    @instance.get('/api/projects/{project}')
    def project_detail(project: str, request: Request):
        with database(get_app_data_dir(request)) as db:
            require_project(db, project)
            row = dict(db.execute('SELECT * FROM projects WHERE id=?', (project,)).fetchone())
            row['analysis'] = json.loads(row['analysis'])
            row['documents'] = [{k: v for k, v in d.items() if k != 'pages'} | {'page_count': len(d['pages']), 'has_text': all(bool(p.strip()) for p in d['pages'])} for d in read_documents(db, project)]
            row['findings'] = [{**json.loads(r['payload']), **{k: r[k] for k in ('id', 'status', 'reply_id', 'note', 'updated_at')}} for r in db.execute('SELECT * FROM findings WHERE project_id=? ORDER BY updated_at,id', (project,))]
            row['events'] = [dict(r) for r in db.execute('SELECT * FROM events WHERE project_id=? ORDER BY created_at DESC', (project,))]
            return row

    @instance.post('/api/projects/{project}/documents', status_code=201)
    async def upload_document(project: str, request: Request, role: str = Form(...), file: UploadFile = File(...)):
        if role not in ROLES:
            raise HTTPException(422, 'Choose a supported document role.')
        content = await file.read(MAX_BYTES + 1)
        await file.close()
        if len(content) > MAX_BYTES:
            raise HTTPException(413, 'PDF must be 20 MB or smaller.')
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            require_project(db, project)
            doc_id = store_document(db, project, Path(file.filename or 'Document.pdf').name, role, content, data_dir=d_dir)
        return {'id': doc_id}

    @instance.get('/api/documents/{document}/file')
    def document_file(document: str, request: Request):
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            row = db.execute('SELECT name FROM documents WHERE id=?', (document,)).fetchone()
        if not row:
            raise HTTPException(404, 'Document not found.')
        return FileResponse(d_dir / f'{document}.pdf', media_type='application/pdf', filename=row['name'], content_disposition_type='inline')

    @instance.post('/api/projects/{project}/review')
    def review_project(project: str, request: Request):
        with database(get_app_data_dir(request)) as db:
            require_project(db, project)
            return run_review(db, project)

    @instance.get('/api/documents/{document}/pages/{page}')
    def render_page(document: str, page: int, request: Request):
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            row = db.execute('SELECT pages FROM documents WHERE id=?', (document,)).fetchone()
        if not row:
            raise HTTPException(404, 'Document not found.')
        if page < 1 or page > len(json.loads(row['pages'])):
            raise HTTPException(404, 'Page not found.')
        with pymupdf.open(d_dir / f'{document}.pdf') as pdf:
            source = pdf[page - 1]
            scale = min(2.0, 1600 / max(source.rect.width, source.rect.height, 1))
            pixmap = source.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            return Response(pixmap.tobytes('png'), media_type='image/png', headers={'Cache-Control': 'private, max-age=3600'})

    @instance.patch('/api/projects/{project}/findings/{finding}')
    def decide(project: str, finding: str, body: Decision, request: Request):
        if len(body.note.strip()) < 8:
            raise HTTPException(422, 'Add a meaningful review note (at least 8 characters).')
        with database(get_app_data_dir(request)) as db:
            require_project(db, project)
            if not db.execute('SELECT id FROM findings WHERE id=? AND project_id=?', (finding, project)).fetchone():
                raise HTTPException(404, 'Finding not found.')
            if body.status == 'resolved':
                if not body.confirmed:
                    raise HTTPException(422, 'Engineer confirmation is required.')
                if not db.execute("SELECT id FROM documents WHERE id=? AND project_id=? AND role='reply'", (body.reply_id, project)).fetchone():
                    raise HTTPException(422, 'Select a reply document from this project as resolution evidence.')
            db.execute('UPDATE findings SET status=?,reply_id=?,note=?,updated_at=? WHERE id=?', (body.status, body.reply_id if body.status == 'resolved' else None, body.note.strip(), now(), finding))
            audit(db, project, 'Finding resolved' if body.status == 'resolved' else 'Finding reopened', f'{finding[:8]} · {body.note.strip()}')
        return {'ok': True}

    @instance.post('/api/projects/{project}/sample-reply', status_code=201)
    def sample_reply(project: str, request: Request):
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            require_project(db, project)
            if not db.execute('SELECT demo FROM projects WHERE id=?', (project,)).fetchone()['demo']:
                raise HTTPException(422, 'Sample replies are only available in the fictional project.')
            path = d_dir / f'{uuid.uuid4().hex}.pdf'
            make_pdf(path, 'Simulated roads team reply', ['SIMULATED RESPONSE - NOT AN AUTHORITY APPROVAL', 'Road drawing R-201 has been coordinated to A-101 revision B.', 'The driveway is shown on the right side in the revised road drawing.', 'This reply concerns the road item only. Utility review is not addressed.'])
            try:
                document = store_document(db, project, 'Simulated roads reply.pdf', 'reply', path.read_bytes(), data_dir=d_dir)
            finally:
                path.unlink(missing_ok=True)
        return {'id': document}

    @instance.get('/api/projects/{project}/export')
    def export_checklist(project: str, request: Request):
        data = project_detail(project, request)
        return JSONResponse(data, headers={'Content-Disposition': 'attachment; filename="plotline-review.json"'})

    @instance.post('/api/projects/{project}/next-revision', status_code=201)
    def next_revision(project: str, request: Request):
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            require_project(db, project)
            source = db.execute("SELECT name, location FROM projects WHERE id=?", (project,)).fetchone()
            documents = read_documents(db, project)
            if not any(d["role"] == "revised" for d in documents):
                raise HTTPException(422, "Upload a revised plan before starting a new comparison.")
            target = uuid.uuid4().hex
            db.execute("INSERT INTO projects VALUES (?, ?, ?, 0, ?, '{}')",
                       (target, source["name"] + " · next revision", source["location"], now()))
            audit(db, target, "Revision comparison created", f"Previous project: {project}")
            for document in documents:
                if document["role"] in ("baseline", "reply"):
                    continue
                role = "baseline" if document["role"] == "revised" else document["role"]
                store_document(db, target, document["name"], role, (d_dir / (document["id"] + ".pdf")).read_bytes(), data_dir=d_dir)
            audit(db, project, "Next revision started", f"New project: {target}")
        return {"id": target}

    @instance.get('/api/projects/{project}/difference/{page}')
    def plan_difference(project: str, page: int, request: Request):
        d_dir = get_app_data_dir(request)
        with database(d_dir) as db:
            require_project(db, project)
            plans = {r['role']: d_dir / (r['id'] + '.pdf') for r in db.execute(
                "SELECT role,id FROM documents WHERE project_id=? AND role IN ('baseline','revised')", (project,)
            )}
        if len(plans) != 2:
            raise HTTPException(422, 'Upload both plans first.')
        try:
            return Response(difference(plans['baseline'], plans['revised'], page), media_type='image/png')
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @instance.post('/api/projects/{project}/findings/{finding}/question')
    def question(project: str, finding: str, request: Request):
        with database(get_app_data_dir(request)) as db:
            row = db.execute("SELECT payload FROM findings WHERE project_id=? AND id=?", (project, finding)).fetchone()
        if not row:
            raise HTTPException(404, "Finding not found.")
        try:
            return draft_question(json.loads(row["payload"]))
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise HTTPException(503, "Local model unavailable. Start Ollama and install the model specified in the setup guide.") from error

    @instance.middleware("http")
    async def fixture_routes(request, call_next):
        path = request.url.path
        if path.startswith(("/api/v2/demo/", "/api/v2/templates/", "/api/v2/benchmark/")) or path.endswith("/sample-reply"):
            if not fixtures_enabled(get_app_data_dir(request)):
                return JSONResponse({"detail": "Unavailable"}, status_code=404)
        return await call_next(request)

    instance.include_router(v2_router)

    dist_dir = Path(__file__).resolve().parents[1] / 'frontend' / 'dist'
    if dist_dir.exists():
        instance.mount('/', StaticFiles(directory=dist_dir, html=True), name='frontend')
    return instance


app = create_app()
