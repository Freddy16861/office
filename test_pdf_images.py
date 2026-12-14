"""Image selection must delete an occurrence without deleting shared resources elsewhere."""
import tempfile
from pathlib import Path
import pymupdf
from fastapi.testclient import TestClient
from server.services.pdf_image_objects import image_objects, delete_images
from server.services import pdf_edit_service as edit


def edit_session(client, route):
    """Open an editor session on the document's current file, as the reader does."""
    current = client.get(route + '/file')
    assert current.status_code == 200, current.text
    opened = client.post('/api/pdf/edit/open', files={'file': ('current.pdf', current.content, 'application/pdf')})
    assert opened.status_code == 200, opened.text
    return opened.json()


def fixture(path, nested=False, rotated=False):
    source = pymupdf.open()
    page = source.new_page(width=400, height=500)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 30), False)
    pix.clear_with(40)
    xref = page.insert_image((30, 40, 90, 100), stream=pix.tobytes("png"))
    page.insert_image((160, 40, 220, 100), xref=xref)
    page.insert_text((30, 150), "Retained text")
    page.add_text_annot((300, 200), "Retained annotation")
    if nested:
        target = pymupdf.open()
        p = target.new_page(width=850, height=550)
        p.show_pdf_page(pymupdf.Rect(0, 0, 400, 500), source, 0)
        p.show_pdf_page(pymupdf.Rect(430, 0, 830, 500), source, 0)
        source.close()
        source = target
    else:
        source.fullcopy_page(0)
    if rotated:
        source[0].set_cropbox(pymupdf.Rect(10, 20, 390, 480))
        source[0].set_rotation(90)
    source.save(path)
    source.close()


def run():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, nested, rotated in [("shared",False,False),("nested",True,False),("rotated",False,True)]:
            path = root / (name + ".pdf")
            fixture(path, nested, rotated)
            objects = image_objects(str(path), 0)
            assert len(objects) == (4 if nested else 2), objects
            assert all(0 <= item["x"] <= 1 and 0 < item["w"] <= 1 for item in objects)
            before = pymupdf.open(path)
            untouched = before[0].get_image_info()[1]["bbox"]
            pixels = before[0].get_pixmap(clip=untouched).samples if not rotated else None
            content, pages = delete_images(before, [{"page":0,"id":objects[0]["id"]}])
            after = pymupdf.open(stream=content,filetype="pdf")
            assert len(after[0].get_image_info()) == len(objects)-1
            assert "Retained text" in after[0].get_text()
            if not nested:
                assert len(after[1].get_image_info()) == 2
                assert list(after[0].annots())[0].info["content"] == "Retained annotation"
            if pixels:
                assert after[0].get_pixmap(clip=untouched).samples == pixels
            try:
                delete_images(before,[{"page":0,"id":"999999"}])
                raise AssertionError("Invalid image ID accepted")
            except ValueError:
                pass
            result = root / (name + "-edited.pdf")
            edit.apply_items(str(path),str(result),[],delete_images=[{"page":0,"id":objects[0]["id"]}])
            with pymupdf.open(result) as doc:
                assert len(doc[0].get_image_info()) == len(objects)-1
            before.close();after.close()
            print("PASS",name)
        # Inline images have no reusable XObject and still need occurrence IDs.
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=200, height=200)
        inline = DecodedStreamObject()
        inline.set_data(b"q 40 0 0 40 20 20 cm BI /W 1 /H 1 /BPC 8 /CS /RGB ID " + bytes([30, 40, 50]) + b" EI Q")
        page.replace_contents(inline)
        path = root / "inline.pdf"
        writer.write(path)
        images = image_objects(str(path), 0)
        assert len(images) == 1
        with pymupdf.open(path) as doc:
            content, _ = delete_images(doc, [{"page": 0, "id": images[0]["id"]}])
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            assert not doc[0].get_image_info()
        print("PASS inline image")
        from server.main import app
        client=TestClient(app)
        source=root/'shared.pdf'
        opened=client.post('/api/doc/open',files={'file':('images.pdf',source.read_bytes(),'application/pdf')})
        assert opened.status_code==200,opened.text
        info=opened.json();route='/api/doc/'+info['id']
        snap=edit_session(client, route)
        listed=client.get('/api/pdf/edit/'+snap['token']+'/images/0')
        assert listed.status_code==200,listed.text
        deletion={'page':0,'id':listed.json()['images'][0]['id']}
        saved=client.post('/api/pdf/edit/apply',json={'token':snap['token'],'delete_images':[deletion]})
        assert saved.status_code==200,saved.text
        applied=client.post(route+'/apply',json={'filename':saved.json()['filename'],'tool':'edit-pdf'})
        assert applied.status_code==200,applied.text
        def count():
            with pymupdf.open(stream=client.get(route+'/file').content,filetype='pdf') as doc:
                assert len(doc[1].get_image_info())==2
                return len(doc[0].get_image_info())
        assert count()==1
        assert client.post(route+'/undo').status_code==200 and count()==2
        assert client.post(route+'/redo').status_code==200 and count()==1
        assert client.post('/api/pdf/edit/apply',json={'token':snap['token'],'delete_images':[{'page':0,'id':'bad'}]}).status_code==422
        print('PASS API save, ownership session, undo, redo, invalid ID')

        # Move/resize a native image occurrence without breaking shared occurrences
        snap2 = edit_session(client, route)
        listed2 = client.get('/api/pdf/edit/' + snap2['token'] + '/images/0').json()
        img_id = listed2['images'][0]['id']
        png_res = client.get('/api/pdf/edit/' + snap2['token'] + '/image/0', params={'id': img_id})
        assert png_res.status_code == 200 and png_res.content[:4] == b'\x89PNG'
        moved_res = client.post('/api/pdf/edit/apply', json={
            'token': snap2['token'],
            'move_images': [{'page': 0, 'id': img_id, 'x': 0.5, 'y': 0.5, 'w': 0.25, 'h': 0.2}],
        })
        assert moved_res.status_code == 200, moved_res.text
        with pymupdf.open(stream=client.get('/api/download/' + moved_res.json()['filename']).content, filetype='pdf') as doc:
            boxes = doc[0].get_image_info()
            assert len(boxes) == 1
            r = pymupdf.Rect(boxes[0]['bbox'])
            assert abs(r.x0 / doc[0].rect.width - 0.5) < 0.02
            assert abs(r.y0 / doc[0].rect.height - 0.5) < 0.02
            assert len(doc[1].get_image_info()) == 2
        print('PASS native image extract, move & resize')

        # Multi-signature sign-in sheet splitting + inpaint move + manual extract + text move
        import cv2, numpy as np
        sheet_img = np.full((600, 800, 3), 255, dtype=np.uint8)
        cv2.rectangle(sheet_img, (40, 80), (760, 520), (30, 30, 30), 2)
        cv2.line(sheet_img, (40, 160), (760, 160), (30, 30, 30), 2)
        # 3 side-by-side signatures in one cell
        cv2.line(sheet_img, (95, 240), (140, 240), (10, 10, 10), 3)
        cv2.line(sheet_img, (115, 225), (115, 280), (10, 10, 10), 3)
        cv2.line(sheet_img, (150, 235), (195, 235), (10, 10, 10), 3)
        cv2.line(sheet_img, (150, 265), (195, 265), (10, 10, 10), 3)
        cv2.circle(sheet_img, (305, 255), 20, (10, 30, 140), 3)
        cv2.line(sheet_img, (340, 235), (385, 280), (10, 30, 140), 3)
        cv2.ellipse(sheet_img, (495, 255), (22, 18), 0, 0, 360, (10, 10, 10), 3)
        cv2.line(sheet_img, (535, 235), (585, 235), (10, 10, 10), 3)
        cv2.line(sheet_img, (560, 235), (560, 280), (10, 10, 10), 3)

        sheet_pdf = root / 'signin.pdf'
        with pymupdf.open() as sdoc:
            sp = sdoc.new_page(width=800, height=600)
            ok, buf = cv2.imencode('.png', sheet_img)
            assert ok
            sp.insert_image((0, 0, 800, 600), stream=buf.tobytes())
            sp.insert_text((60, 45), 'HeaderTitle', fontsize=18)
            sp.insert_text((300, 45), 'NeighborText', fontsize=18)
            sdoc.save(sheet_pdf)

        s_open = client.post('/api/doc/open', files={'file': ('signin.pdf', sheet_pdf.read_bytes(), 'application/pdf')}).json()
        s_snap = edit_session(client, '/api/doc/' + s_open['id'])
        s_listed = client.get('/api/pdf/edit/' + s_snap['token'] + '/images/0').json()
        assert len(s_listed['images']) == 1
        assert len(s_listed['regions']) == 3, s_listed['regions']
        reg0 = s_listed['regions'][0]
        reg_png = client.get('/api/pdf/edit/' + s_snap['token'] + '/image/0', params={
            'id': reg0['parent_id'], 'x': reg0['x'], 'y': reg0['y'], 'w': reg0['w'], 'h': reg0['h'], 'transparent': True,
        })
        assert reg_png.status_code == 200 and reg_png.content[:4] == b'\x89PNG'

        spans = client.get('/api/pdf/edit/' + s_snap['token'] + '/text/0').json()['spans']
        header_span = next(s for s in spans if 'HeaderTitle' in s['text'])
        s_apply = client.post('/api/pdf/edit/apply', json={
            'token': s_snap['token'],
            'replacements': [{'page': 0, 'span': header_span['id'], 'text': 'HeaderTitle', 'x': 0.55, 'y': 0.82, 'w': 0.25, 'h': 0.05}],
            'region_edits': [{
                'page': 0, 'parent_id': reg0['parent_id'], 'action': 'move',
                'src': {'x': reg0['x'], 'y': reg0['y'], 'w': reg0['w'], 'h': reg0['h']},
                'dst': {'x': 0.12, 'y': 0.72, 'w': reg0['w'], 'h': reg0['h']},
                'remove_white': True,
            }],
        })
        assert s_apply.status_code == 200, s_apply.text
        with pymupdf.open(stream=client.get('/api/download/' + s_apply.json()['filename']).content, filetype='pdf') as out_doc:
            pix = out_doc[0].get_pixmap()
            arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)
            assert arr[225:280, 95:200].min() > 220
            assert arr[int(0.72*600):int((0.72+reg0['h'])*600), int(0.12*800):int((0.12+reg0['w'])*800)].min() < 80
            assert arr[235:280, 280:390].min() < 80
            words = out_doc[0].get_text('words')
            moved_header = [w for w in words if 'HeaderTitle' in w[4]]
            kept_neighbor = [w for w in words if 'NeighborText' in w[4]]
            assert moved_header and moved_header[0][1] > 400
            assert kept_neighbor and kept_neighbor[0][1] < 80
        print('PASS multi-signature split, inpaint move, and native text move')

        # Transparent overlay (RGB=0, strokes in SMask/alpha) must clear alpha when moved twice
        trans_pdf = root / 'trans_overlay.pdf'
        with pymupdf.open() as tdoc:
            tp = tdoc.new_page(width=600, height=800)
            tp.draw_rect((100, 100, 500, 750), color=(0, 0, 0), width=1.5)
            tp.draw_line((300, 100), (300, 750), color=(0, 0, 0), width=1.5)
            rgba = np.zeros((800, 600, 4), dtype=np.uint8)
            alpha = np.zeros((800, 600), dtype=np.uint8)
            cv2.line(alpha, (320, 660), (420, 710), 255, 4)
            cv2.line(alpha, (320, 710), (420, 660), 255, 4)
            cv2.circle(alpha, (360, 400), 25, 255, 4)
            rgba[..., 3] = alpha
            ok, buf = cv2.imencode('.png', cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
            assert ok
            tp.insert_image((0, 0, 600, 800), stream=buf.tobytes())
            tdoc.save(trans_pdf)

        t_open = client.post('/api/doc/open', files={'file': ('trans.pdf', trans_pdf.read_bytes(), 'application/pdf')}).json()
        t_route = '/api/doc/' + t_open['id']
        t_snap = edit_session(client, t_route)
        t_listed = client.get('/api/pdf/edit/' + t_snap['token'] + '/images/0').json()
        assert len(t_listed['regions']) == 2, t_listed['regions']
        t_reg = t_listed['regions'][-1]
        t_apply1 = client.post('/api/pdf/edit/apply', json={
            'token': t_snap['token'],
            'region_edits': [{
                'page': 0, 'parent_id': t_reg['parent_id'], 'action': 'move',
                'src': {'x': t_reg['x'], 'y': t_reg['y'], 'w': t_reg['w'], 'h': t_reg['h']},
                'dst': {'x': 0.12, 'y': 0.72, 'w': t_reg['w'], 'h': t_reg['h']},
                'remove_white': True,
            }],
        })
        assert t_apply1.status_code == 200, t_apply1.text
        t_doc_apply1 = client.post(t_route + '/apply', json={'filename': t_apply1.json()['filename'], 'tool': 'edit-pdf'}).json()
        t_snap2 = edit_session(client, t_route)
        t_listed2 = client.get('/api/pdf/edit/' + t_snap2['token'] + '/images/0').json()
        moved_one = next(im for im in t_listed2['images'] if 0.05 < im['x'] < 0.2)
        t_apply2 = client.post('/api/pdf/edit/apply', json={
            'token': t_snap2['token'],
            'move_images': [{'page': 0, 'id': moved_one['id'], 'x': 0.12, 'y': 0.85, 'w': moved_one['w'], 'h': moved_one['h']}],
        })
        assert t_apply2.status_code == 200, t_apply2.text
        t_doc_apply2 = client.post(t_route + '/apply', json={'filename': t_apply2.json()['filename'], 'tool': 'edit-pdf'}).json()
        with pymupdf.open(stream=client.get(t_route + '/file').content, filetype='pdf') as t_out:
            px = t_out[0].get_pixmap()
            a = np.frombuffer(px.samples, np.uint8).reshape(px.h, px.w, 3)
            assert a[660:710, 320:420].min() > 240, a[660:710, 320:420].min()
            assert a[int(0.72*800):int(0.72*800+60), 105:190].min() > 240
            assert a[int(0.85*800):int(0.85*800+60), 105:190].min() < 20
            assert a[375:425, 335:385].min() < 20
            assert a[685, 300].min() < 100
        print('PASS transparent overlay double move without copy')

        # Vector signatures + Ink annotation + narrow 4-signature column must all split and move cleanly
        vec_pdf = root / 'vec_and_ink.pdf'
        with pymupdf.open() as vdoc:
            vp = vdoc.new_page(width=600, height=800)
            vp.draw_rect((100, 150, 500, 700), color=(0, 0, 0), width=1.5)
            vp.draw_line((300, 150), (300, 700), color=(0, 0, 0), width=1.5)
            vp.draw_line((100, 350), (500, 350), color=(0, 0, 0), width=1.5)
            vp.draw_line((100, 410), (500, 410), color=(0, 0, 0), width=1.5)
            # Vector signature 1 (row 1: y=310..345)
            s1 = vp.new_shape()
            s1.draw_bezier((315, 320), (335, 310), (350, 345), (370, 325))
            s1.draw_line((375, 318), (395, 342))
            s1.finish(color=(0.1, 0.1, 0.1), width=1.8)
            s1.commit()
            # Vector signature 2 (row 2: y=365..400)
            s2 = vp.new_shape()
            s2.draw_bezier((315, 375), (340, 365), (360, 398), (390, 375))
            s2.finish(color=(0.1, 0.1, 0.1), width=1.8)
            s2.commit()
            # Ink annotation signature 3 (row 3: y=425..460)
            ink = vp.add_ink_annot([[(320, 430), (355, 455), (390, 430)]])
            ink.set_colors(stroke=(0.1, 0.1, 0.1))
            ink.set_border(width=2.0)
            ink.update()
            vdoc.save(vec_pdf)

        v_open = client.post('/api/doc/open', files={'file': ('vec_and_ink.pdf', vec_pdf.read_bytes(), 'application/pdf')}).json()
        v_route = '/api/doc/' + v_open['id']
        v_snap = edit_session(client, v_route)
        v_listed = client.get('/api/pdf/edit/' + v_snap['token'] + '/images/0').json()
        vec_regs = [r for r in v_listed['regions'] if r.get('kind') == 'vector']
        ink_regs = [r for r in v_listed['regions'] if r.get('kind') == 'annot']
        assert len(vec_regs) == 2, v_listed['regions']
        assert len(ink_regs) == 1, v_listed['regions']
        vr = vec_regs[0]
        ar = ink_regs[0]
        assert client.get('/api/pdf/edit/' + v_snap['token'] + '/image/0', params={
            'kind': 'vector', 'x': vr['x'], 'y': vr['y'], 'w': vr['w'], 'h': vr['h'],
        }).content[:4] == b'\x89PNG'
        assert client.get('/api/pdf/edit/' + v_snap['token'] + '/image/0', params={
            'kind': 'annot', 'annot_xref': ar['annot_xref'],
        }).content[:4] == b'\x89PNG'
        v_apply = client.post('/api/pdf/edit/apply', json={
            'token': v_snap['token'],
            'region_edits': [
                {
                    'page': 0, 'parent_id': None, 'action': 'vector_move',
                    'src': {'x': vr['x'], 'y': vr['y'], 'w': vr['w'], 'h': vr['h']},
                    'dst': {'x': 0.18, 'y': 0.72, 'w': vr['w'], 'h': vr['h']},
                },
                {
                    'page': 0, 'parent_id': None, 'annot_xref': ar['annot_xref'], 'action': 'annot_move',
                    'src': {'x': ar['x'], 'y': ar['y'], 'w': ar['w'], 'h': ar['h']},
                    'dst': {'x': 0.18, 'y': 0.80, 'w': ar['w'], 'h': ar['h']},
                },
            ],
        })
        assert v_apply.status_code == 200, v_apply.text
        with pymupdf.open(stream=client.get('/api/download/' + v_apply.json()['filename']).content, filetype='pdf') as v_out:
            px = v_out[0].get_pixmap()
            a = np.frombuffer(px.samples, np.uint8).reshape(px.h, px.w, 3)
            assert a[310:345, 315:395].min() > 240
            assert a[425:460, 320:390].min() > 240
            assert a[365:400, 315:395].min() < 80
            assert a[int(0.72*800):int(0.72*800+50), int(0.18*600):int(0.18*600+90)].min() < 80
            assert a[int(0.80*800):int(0.80*800+50), int(0.18*600):int(0.18*600+90)].min() < 80
            assert a[350, 350].min() < 100 and a[410, 350].min() < 100
        print('PASS vector & ink annotation signature detection and move')

if __name__=='__main__':
    run()
