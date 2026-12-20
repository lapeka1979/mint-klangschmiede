"""Sequential automatic review, retention, cancellation and safe saving."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import patch

from klangschmiede.batch import BatchItem, render_batch, unique_sources, save_suggestions
from klangschmiede.comparison import Comparison, ORIGINAL, source_identity
from klangschmiede.engine import EngineError, Cancelled, set_cancel_event, Analysis
from klangschmiede.quality import Signature, QualityReport, Change


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.files=[]
        for name in ('one.wav','two.wav','three.wav','four.wav'):
            p=self.root/name;p.write_bytes(name.encode());self.files.append(str(p))
        self.work=[]

    def tearDown(self):
        set_cancel_event(None)
        self.tmp.cleanup()

    def fake(self,source,fmt,ai,progress,proposal=True):
        folder=Path(tempfile.mkdtemp(dir=self.root));self.work.append(folder)
        paths={}
        for name in ('a.wav','b.wav','c.wav','master.wav','unneeded.wav'):
            p=folder/name;p.write_bytes(name.encode());paths[name]=p
        pv=Comparison(source,{ORIGINAL:paths['a.wav'],'high':paths['b.wav'],'other':paths['c.wav']},
                      {'high':paths['master.wav'],'other':paths['unneeded.wav']},{},{},{},True,fmt,0,2,str(folder),
                      source_identity=source_identity(source))
        level = Analysis(-16,-3,3)
        sig = Signature(12,48000,2,{},10,5,20,.8)
        pv.full_analyses = {ORIGINAL:level,"high":level}
        pv.full_reports = {"high":QualityReport(sig,sig,level,level,[],"")}
        pv.source_seconds = 12
        pv.export_seconds = {"high":12}
        pv.offsets = {"high":0}
        pv.export_identities = {"high":source_identity(paths["master.wav"])}
        progress('done',1.)
        return SimpleNamespace(comparison=pv,suggestion='high' if proposal else None,message='checked',
                               ai_note='AI unavailable' if ai else '',quality_note='Hörhinweis für '+Path(source).name,cleanup=pv.cleanup)

    def test_sequential_dedup_failure_and_compact(self):
        duplicate=self.root/'link.wav';duplicate.hardlink_to(self.files[0])
        self.assertEqual(unique_sources([self.files[0],str(duplicate),self.files[0]]),[self.files[0]])
        progress=[]
        def render(source,fmt,ai,cb):
            if source==self.files[1]:
                raise EngineError('bad audio')
            return self.fake(source,fmt,ai,cb,proposal=source==self.files[0])
        with patch('klangschmiede.batch.render_easy',side_effect=render) as run:
            batch=render_batch([self.files[0],str(duplicate),self.files[1],self.files[2]],'wav',True,lambda m,f:progress.append(f))
        try:
            self.assertEqual(run.call_count,3)
            self.assertEqual([i.status for i in batch.items],['suggested','error','original'])
            self.assertIn('one.wav',batch.items[0].quality_note)
            self.assertIn('three.wav',batch.items[2].quality_note)
            self.assertFalse(batch.items[1].quality_note)
            self.assertEqual(progress,sorted(progress))
            self.assertEqual(progress[-1],1.)
            self.assertTrue(all(not p.exists() for p in self.work))
            paths=[Path(i.comparison.folder) for i in batch.items if i.comparison]
            self.assertEqual(len(list(paths[0].iterdir())),3)
            self.assertEqual(len(list(paths[1].iterdir())),1)
            self.assertFalse((self.root/'klangschmiede').exists())
            save_suggestions(batch,str(self.root/'out'))
            self.assertEqual(batch.items[0].status,'saved')
            self.assertEqual(batch.items[0].saved_path.read_bytes(),b'master.wav')
            self.assertEqual(len(list((self.root/'out'/'vergleich').iterdir())),1)
            save_suggestions(batch,str(self.root/'out'))
            self.assertEqual(len(list((self.root/'out'/'vergleich').iterdir())),1)
            self.assertEqual(Path(self.files[0]).read_bytes(),b'one.wav')
        finally:
            batch.cleanup()
        self.assertTrue(all(not p.exists() for p in paths))

    def test_eta_only_after_success_and_not_at_end(self):
        messages=[]
        with patch("klangschmiede.batch.render_easy",side_effect=self.fake):
            batch=render_batch(self.files[:2],progress=lambda m,f:messages.append((m,f)))
        try:
            self.assertFalse(any("noch ca." in m for m,f in messages if f<.5))
            self.assertTrue(any("noch ca." in m for m,f in messages if .5<=f<1.))
            self.assertFalse(any("noch ca." in m for m,f in messages if f==1.))
        finally:
            batch.cleanup()

    def test_cancel_keeps_completed_rows(self):
        def render(source,fmt,ai,cb):
            if source==self.files[1]:
                raise Cancelled('cancelled')
            return self.fake(source,fmt,ai,cb)
        with patch('klangschmiede.batch.render_easy',side_effect=render):
            batch=render_batch(self.files)
        try:
            self.assertTrue(batch.cancelled)
            self.assertEqual([i.status for i in batch.items],['suggested','waiting','waiting','waiting'])
            self.assertTrue(batch.items[0].can_save)
        finally:
            batch.cleanup()

    def test_reject_source_changed_and_retry_save(self):
        with patch('klangschmiede.batch.render_easy',side_effect=self.fake):
            batch=render_batch(self.files[:3])
        try:
            batch.items[0].decline()
            self.assertFalse(batch.items[0].can_save)
            Path(self.files[1]).write_bytes(b'changed source')
            save_suggestions(batch,str(self.root/'out'))
            self.assertEqual([i.status for i in batch.items],['declined','blocked','saved'])
            self.assertIn('verändert',batch.items[1].save_error)
            self.assertEqual(len(list((self.root/'out'/'vergleich').iterdir())),1)
        finally:
            batch.cleanup()

    def test_bulk_cancel_preserves_completed_exports_and_retry(self):
        event=threading.Event();set_cancel_event(event)
        with patch('klangschmiede.batch.render_easy',side_effect=self.fake):
            batch=render_batch(self.files[:2])
        try:
            def progress(msg,f):
                if f>=.5:
                    event.set()
            output=str(self.root/'out')
            save_suggestions(batch,output,progress)
            self.assertEqual([i.status for i in batch.items],['saved','suggested'])
            event.clear()
            save_suggestions(batch,output)
            self.assertEqual([i.status for i in batch.items],['saved','saved'])
            self.assertEqual(len(list((self.root/'out'/'vergleich').iterdir())),2)
        finally:
            batch.cleanup()

    def test_compact_rejects_external_path_and_keeps_source(self):
        def render(source,fmt,ai,progress):
            result=self.fake(source,fmt,ai,progress)
            result.comparison.clips[ORIGINAL]=Path(source)
            return result
        with patch('klangschmiede.batch.render_easy',side_effect=render):
            batch=render_batch(self.files[:1])
        try:
            self.assertEqual(batch.items[0].status,'error')
            self.assertEqual(Path(self.files[0]).read_bytes(),b'one.wav')
            self.assertTrue(all(not p.exists() for p in self.work))
        finally:
            batch.cleanup()

    def test_cancellation_before_any_work(self):
        event=threading.Event();event.set();set_cancel_event(event)
        with patch('klangschmiede.batch.render_easy') as render:
            batch=render_batch(self.files)
        self.assertTrue(batch.cancelled)
        render.assert_not_called()
        self.assertTrue(all(i.status=='waiting' for i in batch.items))

    def test_final_check_blocks_missing_and_truncated_measurements(self):
        def render(source,fmt,ai,progress):
            result=self.fake(source,fmt,ai,progress)
            if source==self.files[0]:
                result.comparison.full_reports.clear()
            elif source==self.files[1]:
                result.comparison.export_seconds["high"]=11
            elif source==self.files[2]:
                result.comparison.full_reports["high"].warnings.append(Change("Dynamik","Verlust"))
            return result
        with patch("klangschmiede.batch.render_easy",side_effect=render):
            batch=render_batch(self.files)
        try:
            self.assertEqual([i.status for i in batch.items],["blocked","blocked","blocked","suggested"])
            self.assertIn("Gesamtsong-Messung fehlt",batch.items[0].final_check.text())
            self.assertIn("Länge/Versatz",batch.items[1].final_check.text())
            self.assertIn("Dynamik",batch.items[2].final_check.text())
            for item in batch.items[:3]:
                self.assertFalse(item.comparison.exports)
                self.assertFalse(item.review_sections)
                self.assertIsNone(item.listening_vote)
                with self.assertRaises(EngineError):
                    item.save(str(self.root/"out"))
            save_suggestions(batch,str(self.root/"out"))
            self.assertEqual(len(list((self.root/"out"/"vergleich").iterdir())),1)
            batch.items[0].decline()
            self.assertEqual(batch.items[0].status,"declined")
        finally:
            batch.cleanup()

    def test_tampered_master_is_blocked_even_if_size_and_mtime_match(self):
        import os
        with patch("klangschmiede.batch.render_easy",side_effect=self.fake):
            batch=render_batch(self.files[:1])
        try:
            item=batch.items[0]
            master=item.comparison.exports["high"]
            old=master.stat()
            master.write_bytes(b"X"*old.st_size)
            os.utime(master,ns=(old.st_atime_ns,old.st_mtime_ns))
            with self.assertRaisesRegex(EngineError,"Master wurde verändert"):
                item.save(str(self.root/"out"))
            self.assertEqual(item.status,"blocked")
            self.assertFalse(list((self.root/"out"/"vergleich").iterdir()))
            self.assertEqual(Path(item.source).read_bytes(),b"one.wav")
        finally:
            batch.cleanup()

    def test_tampered_source_same_size_mtime_is_blocked(self):
        import os
        with patch("klangschmiede.batch.render_easy",side_effect=self.fake):
            batch=render_batch(self.files[:1])
        try:
            item=batch.items[0]
            source=Path(item.source)
            old=source.stat()
            source.write_bytes(b"X"*old.st_size)
            os.utime(source,ns=(old.st_atime_ns,old.st_mtime_ns))
            with self.assertRaisesRegex(EngineError,"Original wurde verändert"):
                item.save(str(self.root/"out"))
            self.assertEqual(item.status,"blocked")
            self.assertFalse((self.root/"out").exists())
        finally:
            batch.cleanup()

    def test_corrupted_partial_copy_not_published(self):
        from klangschmiede.comparison import file_digest
        with patch("klangschmiede.batch.render_easy",side_effect=self.fake):
            batch=render_batch(self.files[:1])
        try:
            item=batch.items[0]
            def corrupt(path,destination=None):
                if destination is not None:
                    destination.write(b"corrupt")
                    return item.master_digest
                return file_digest(path)
            with patch("klangschmiede.comparison.file_digest",side_effect=corrupt):
                with self.assertRaisesRegex(EngineError,"Zieldatei"):
                    item.save(str(self.root/"out"))
            self.assertEqual(item.status,"blocked")
            self.assertFalse(list((self.root/"out"/"vergleich").iterdir()))
        finally:
            batch.cleanup()

    def test_cancellation_during_copy_removes_partial_and_allows_retry(self):
        from klangschmiede.comparison import file_digest
        with patch("klangschmiede.batch.render_easy",side_effect=self.fake):
            batch=render_batch(self.files[:1])
        try:
            item=batch.items[0]
            def cancel(path,destination=None):
                if destination is not None:
                    destination.write(b"partial")
                    raise Cancelled("abgebrochen")
                return file_digest(path)
            with patch("klangschmiede.comparison.file_digest",side_effect=cancel):
                save_suggestions(batch,str(self.root/"out"))
            self.assertTrue(item.can_save)
            self.assertFalse(list((self.root/"out"/"vergleich").iterdir()))
            item.save(str(self.root/"out"))
            self.assertEqual(item.status,"saved")
        finally:
            batch.cleanup()

    def test_preference_context_survives_compaction_and_bulk_save_does_not_vote(self):
        from klangschmiede.personal import ListeningVote
        from klangschmiede.blind import PreferenceStore
        store=PreferenceStore(self.root/"prefs.sqlite")
        vote=ListeningVote("digest","wav","tame_highs=10","high",source_identity(self.files[0]))
        def render(source,fmt,ai,cb,preferences=None,learn=True):
            self.assertIs(preferences,store)
            self.assertFalse(learn)
            result=self.fake(source,fmt,ai,cb)
            result.listening_vote=vote
            return result
        with patch("klangschmiede.batch.render_easy",side_effect=render):
            batch=render_batch(self.files[:1],preferences=store,learn=False)
        try:
            self.assertEqual(batch.items[0].listening_vote,vote)
            save_suggestions(batch,str(self.root/"out"))
            self.assertEqual(batch.items[0].status,"saved")
            self.assertFalse(store.easy_counts("wav"))
        finally:
            batch.cleanup()
