import { useState } from 'react';

export function DifferenceViewer({projectId, pages}: {projectId: string; pages: number}) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [failed, setFailed] = useState(false);
  return <div className="overlay-viewer">
    <button className="button" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? 'Hide change overlay' : 'Highlight visual changes'}
    </button>
    {open && <div>
      <p>Orange marks changed pixels. Check that the sheets line up before interpreting the overlay.</p>
      <label>Sheet <select value={page} onChange={event => {
        setPage(Number(event.target.value));
        setFailed(false);
      }}>{Array.from({length: pages}, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}</select></label>
      {failed ? <p role="alert">Overlay unavailable for this sheet. Compare the original pages side by side.</p> :
        <img key={page} alt={`Changed pixels on sheet ${page}`} onError={() => setFailed(true)}
             src={`/api/projects/${projectId}/difference/${page}`}/>}
    </div>}
  </div>;
}
