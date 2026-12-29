import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app import create_app
from backend.sheet_review import compare, cv, np, pdf, describe, json


class SheetReviewTests(unittest.TestCase):
    def test_transformed_and_unrelated(self):
        gray = np.full((700,900),255,np.uint8)
        for i,(x,y) in enumerate(np.random.default_rng(45).integers(50,630,(75,2))):
            cv.putText(gray,str(i),(int(x),int(y)),0,.65,0,2)
        rotated = cv.warpAffine(gray,cv.getRotationMatrix2D((450,350),6,.93),(900,700),borderValue=255)
        cv.rectangle(rotated,(725,200),(780,280),0,4)
        result = compare((gray,{}),(rotated,{}))
        self.assertGreater(result['landmarks'],20)
        self.assertEqual(result['changes'][0]['kind'],'Added')
        with self.assertRaises(ValueError):
            compare((gray,{}),(np.full_like(gray,255),{}))

    def test_mask(self):
        blank=np.full((200,400),255,np.uint8)
        changed=blank.copy()
        cv.rectangle(changed,(350,140),(380,170),0,2)
        pair=((blank,{}),(changed,{'words':[[.85,.65,.98,.91,'DATE','title']]}),[1,0,0,0,0])
        self.assertEqual(compare(*pair)['total'],0)
        self.assertEqual(compare(*pair,hide_text=False)['total'],1)
        self.assertEqual(compare(*pair,hide_text=False,margin=20)['total'],0)

    def test_public_sheets(self):
        folder=Path(__file__).resolve().parents[1]/'Test Drawings'
        if not (folder/'Ottawa-Original.png').exists():
            self.skipTest('Public page crops unavailable')
        def load(name):
            return cv.imread(str(folder/(name+'.png')),0),{}
        a,b=load('Ottawa-Original'),load('Ottawa-Revised')
        r=compare(a,b)
        self.assertGreater(r['coverage'],85)
        x,y,w,h=r['changes'][0]['box']
        self.assertTrue(x<180<x+w and y<470<y+h)
        # Sheet frame corners at (14,13), (322,13), (322,616) approximately.
        pair=load('Richmond-Original'),load('Richmond-Option-A')
        manual=compare(*pair,[1,0,4,0,4])
        self.assertGreater(manual['total'],0)

    def test_api(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,PLOTLINE_IGNORE_DOTENV='1',PLOTLINE_TEST_FIXTURES='0'), TestClient(create_app(Path(tmp))) as c:
            root='/api/v2/projects'
            a,b=[root+'/'+c.post(root+'/custom',json={'name':n}).json()['id'] for n in ['First','Other']]
            ids=[]
            for i in range(2):
                with pdf.open() as doc:
                    p=doc.new_page()
                    p.insert_text((20,50),'Keep the route unobstructed')
                    p.draw_circle((150,100),20)
                    p.draw_rect((100+i*30,200,140+i*30,240))
                    data=doc.tobytes()
                res=c.post(a+'/render-sheet',files={'file':('design.pdf',data)})
                self.assertEqual(res.status_code,200)
                self.assertGreater(json.loads(res.json()['analysis'])['primitives']['c'],0)
                ids.append(c.post(a+'/records/drawing',json=dict(title=str(i),**res.json())).json()['id'])
            pair=dict(baseline=ids[0],current=ids[1])
            self.assertEqual(c.post(b+'/sheet-review',json=pair).status_code,404)
            photos=c.get(a+'/records?kind=drawing').json()
            item=next(x['payload'] for x in photos if x['id']==ids[1])
            c.post(a+'/records/drawing',json=dict(**item,id=ids[1],registration='[1,0,0,0,0]',reference=ids[0]))
            self.assertGreater(c.post(a+'/sheet-review',json=pair).json()['total'],0)
            attachment=c.post(a+'/supporting-file',files={'file':('brief.pdf',data)}).json()['id']
            req=dict(title='Clear access',attachment=attachment,page='1',status='Confirmed',evidence='Keep the route unobstructed')
            rid=c.post(a+'/records/requirement',json=req).json()['id']
            path='/requirements/'+rid+'/citation'
            self.assertEqual(c.get(a+path).json()['quote'],req['evidence'])
            self.assertEqual(c.get(b+path).status_code,422)
            for fields in [dict(evidence='Made up clause'),dict(status='Proposed')]:
                c.post(a+'/records/requirement',json={**req,**fields,'id':rid})
                self.assertEqual(c.get(a+path).status_code,422)
