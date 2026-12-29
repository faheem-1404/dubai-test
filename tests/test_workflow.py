import tempfile
import unittest
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from backend import app as module


def pdf_bytes(text=''):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        if text:
            page.insert_text((30, 40), text)
        return pdf.tobytes()


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous = module.DATA
        module.DATA = Path(self.temp.name)
        self.client_context = TestClient(module.app)
        self.client = self.client_context.__enter__()
        self.project = self.client.get('/api/projects').json()[0]['id']

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        module.DATA = self.previous
        self.temp.cleanup()

    def detail(self, project=None):
        return self.client.get(f'/api/projects/{project or self.project}').json()

    def upload(self, role, text='', project=None):
        return self.client.post(f'/api/projects/{project or self.project}/documents', data={'role': role}, files={'file': ('test.pdf', pdf_bytes(text), 'application/pdf')})

    def test_demo_has_two_page_linked_findings_and_valid_source_pdfs(self):
        data = self.detail()
        self.assertEqual(len(data['findings']), 2)
        self.assertEqual(len(data['documents']), 4)
        for finding in data['findings']:
            response = self.client.get(f"/api/documents/{finding['document_id']}/file")
            with pymupdf.open(stream=response.content, filetype='pdf') as pdf:
                self.assertIn(finding['quote'], pdf[finding['page'] - 1].get_text())
            preview = self.client.get(f"/api/documents/{finding['document_id']}/pages/1")
            self.assertEqual(preview.headers['content-type'], 'image/png')
            self.assertTrue(preview.content.startswith(b'\x89PNG'))
            self.assertEqual(self.client.get(f"/api/documents/{finding['document_id']}/pages/0").status_code, 404)

    def test_reply_does_not_clear_any_item_until_confirmed_and_only_clears_road(self):
        reply = self.client.post(f'/api/projects/{self.project}/sample-reply').json()['id']
        self.assertTrue(all(f['status'] == 'open' for f in self.detail()['findings']))
        road = next(f for f in self.detail()['findings'] if 'Roads' in f['owner'])
        path = f"/api/projects/{self.project}/findings/{road['id']}"
        body = {'status': 'resolved', 'note': 'Road reply reviewed against revised plan.', 'reply_id': reply}
        self.assertEqual(self.client.patch(path, json=body).status_code, 422)
        self.assertEqual(self.client.patch(path, json={**body, 'confirmed': True}).status_code, 200)
        self.client.post(f'/api/projects/{self.project}/review')
        data = self.detail()
        self.assertEqual(next(f for f in data['findings'] if 'Roads' in f['owner'])['status'], 'resolved')
        self.assertEqual(next(f for f in data['findings'] if 'Utilities' in f['owner'])['status'], 'open')
        self.assertEqual(len(data['findings']), 2)
        self.assertTrue(any(e['action'] == 'Finding resolved' for e in data['events']))
        self.assertEqual(self.client.patch(path, json={'status': 'open', 'note': 'Reopen for further coordination.'}).status_code, 200)
        self.assertTrue(all(f['status'] == 'open' for f in self.detail()['findings']))

    def test_resolution_requires_reply_in_same_project(self):
        finding = self.detail()['findings'][0]
        path = f"/api/projects/{self.project}/findings/{finding['id']}"
        baseline = self.detail()['documents'][0]['id']
        body = {'status': 'resolved', 'note': 'Evidence reviewed by engineer.', 'confirmed': True, 'reply_id': baseline}
        self.assertEqual(self.client.patch(path, json=body).status_code, 422)
        other = self.client.post('/api/projects', json={'name': 'Other project'}).json()['id']
        reply = self.upload('reply', 'Another project reply', other).json()['id']
        self.assertEqual(self.client.patch(path, json={**body, 'reply_id': reply}).status_code, 422)

    def test_scanned_plans_require_manual_review(self):
        project = self.client.post('/api/projects', json={'name': 'Scanned pack'}).json()['id']
        for role in ('baseline', 'revised'):
            self.assertEqual(self.upload(role, project=project).status_code, 201)
        result = self.client.post(f'/api/projects/{project}/review').json()
        self.assertTrue(any('no extractable text' in w for w in result['warnings']))
        self.assertTrue(any('Manual review' in w for w in result['warnings']))
        self.assertEqual(self.detail(project)['findings'], [])

    def test_unchanged_reference_is_not_flagged_as_stale(self):
        project = self.client.post('/api/projects', json={'name': 'New pack'}).json()['id']
        self.upload('baseline', 'Drawing A-101 revision A\nDriveway location: left side', project)
        self.upload('revised', 'Drawing A-101 revision B\nDriveway location: right side', project)
        self.upload('utility', 'References drawing A-101 revision B.', project)
        self.client.post(f'/api/projects/{project}/review')
        self.assertEqual(self.detail(project)['findings'], [])

    def test_reject_invalid_pdfs_duplicate_plans_and_bad_roles(self):
        response = self.client.post(f'/api/projects/{self.project}/documents', data={'role': 'reply'}, files={'file': ('bad.pdf', b'not a pdf', 'application/pdf')})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.upload('baseline', 'duplicate').status_code, 409)
        self.assertEqual(self.upload('invalid').status_code, 422)

    def test_empty_project_cannot_review_and_cross_project_mutation_rejected(self):
        project = self.client.post('/api/projects', json={'name': 'Empty'}).json()['id']
        self.assertEqual(self.client.post(f'/api/projects/{project}/review').status_code, 422)
        finding = self.detail()['findings'][0]['id']
        self.assertEqual(self.client.patch(f'/api/projects/{project}/findings/{finding}', json={'status': 'open', 'note': 'Wrong project update'}).status_code, 404)

    def test_export_contains_findings_and_audit_and_persists_after_restart(self):
        exported = self.client.get(f'/api/projects/{self.project}/export')
        self.assertIn('attachment', exported.headers['content-disposition'])
        self.assertEqual(len(exported.json()['findings']), 2)
        self.assertGreater(len(exported.json()['events']), 0)
        module.initialize()
        self.assertEqual(len(self.client.get('/api/projects').json()), 1)
        self.assertEqual(len(self.detail()['findings']), 2)

    def test_cross_origin_mutation_rejected(self):
        response = self.client.post('/api/projects', json={'name': 'Attack'}, headers={'Origin': 'https://unrelated.example'})
        self.assertEqual(response.status_code, 403)


if __name__ == '__main__':
    unittest.main()
