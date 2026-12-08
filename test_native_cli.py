import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parent
def invoke(*args):
    return subprocess.run([sys.executable, "-B", str(ROOT/"run.py"), *map(str,args)],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")

class NativeCLI(unittest.TestCase):
    def test_default_destination_rebuild_and_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as p:
            d = Path(p)
            source = d / "Local-25"
            source.mkdir()
            image = source / "001.png"
            Image.new("RGB", (96, 144), "white").save(image)
            original = image.read_bytes()
            kfx = d / "Local-25.kfx"
            mobi = d / "Local-25.mobi"
            epub = d / "Local-25.epub"
            for f in (kfx, mobi, epub):
                f.write_bytes(b"old " + f.suffix.encode())
            plan = invoke("convert", source, "--dry-run")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertEqual(json.loads(plan.stdout)["volumes"][0]["would_replace"], [str(kfx.resolve()), str(mobi.resolve())])
            opts = ("--no-processing", "--device", "cpu")
            rebuilt = invoke("convert", source, *opts)
            self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr)
            self.assertEqual(kfx.read_bytes()[:4], b"CONT")
            self.assertEqual(mobi.read_bytes()[60:68], b"BOOKMOBI")
            self.assertEqual(epub.read_bytes(), b"old .epub")
            self.assertEqual(image.read_bytes(), original)
            backup, = d.glob(".maic-backup-*")
            self.assertEqual((backup / kfx.name).read_bytes(), b"old .kfx")
            self.assertEqual((backup / mobi.name).read_bytes(), b"old .mobi")
            self.assertFalse((backup / epub.name).exists())
            alt = d / "experiments"
            alt.mkdir()
            result = alt / kfx.name
            result.write_bytes(b"experiment")
            no_replace = invoke("convert", source, "-o", alt, "-f", "kfx", *opts)
            self.assertNotEqual(no_replace.returncode, 0)
            self.assertEqual(result.read_bytes(), b"experiment")
            replace = invoke("convert", source, "-o", alt, "--replace", "-f", "kfx", *opts)
            self.assertEqual(replace.returncode, 0, replace.stderr)
            self.assertEqual(result.read_bytes()[:4], b"CONT")

    def test_publish_rolls_back_on_second_file_failure(self):
        from maic.cli import output_stamp, publish_books
        with tempfile.TemporaryDirectory() as p:
            d = Path(p)
            job = d / "stage"
            job.mkdir()
            files = ["test.kfx", "test.mobi"]
            targets = [d/f for f in files]
            staged = [job/f for f in files]
            for f in targets:
                f.write_bytes(b"original")
            staged[0].write_bytes(b"CONT" + bytes(76))
            staged[1].write_bytes(bytes(60) + b"BOOKMOBI" + bytes(12))
            stamps = list(map(output_stamp, targets))
            real_replace = Path.replace
            def fail_second(src, dest):
                if src == staged[1]:
                    raise OSError("simulated failure")
                return real_replace(src, dest)
            with patch.object(Path, "replace", fail_second):
                with self.assertRaisesRegex(OSError, "simulated"):
                    publish_books(staged, targets, stamps)
            self.assertEqual([f.read_bytes() for f in targets], [b"original"] * 2)
            backup, = d.glob(".maic-backup-*")
            self.assertEqual([(backup/f).read_bytes() for f in files], [b"original"] * 2)

    def test_cli_native_and_preservation(self):
        with tempfile.TemporaryDirectory() as p:
            d=Path(p)
            s=d/"Sample-24"
            names={"Chapter 197": "Test chapter alpha", "Chapter 198": "Test chapter beta"}
            for name in names:
                (s/name).mkdir(parents=True)
                for num in (1,2):
                    image=Image.new("RGB",(96,144),"white")
                    draw=ImageDraw.Draw(image)
                    draw.rectangle((7,7,88,135),outline="black",width=2)
                    draw.line((9,11,83,130),fill="black",width=4)
                    image.save(s/name/f"{num:03}.png")
            sc=d/"Sample-24.sidecar.json"
            sc.write_text(json.dumps({"excluded":["Chapter 197/001.png"],"no-crop":["Chapter 197/002.png"],
                                      "bookmarks":[{"relPath":"Chapter 198/001.png","name":"Manual bookmark"}]}))
            cn=d/"chapter_names.json"
            cn.write_text(json.dumps({"volumes":[{"volume":24,"chapters":[{"number":197,"title":names["Chapter 197"]},
                                                                         {"number":198,"title":names["Chapter 198"]}]}]}))
            inputs=list(s.rglob("*.png"))+[sc,cn]
            before={p: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
            cfg=d/"preset.json"
            cfg.write_text(json.dumps({"jpeg_quality":80,"manga_mode":True,"facing_pages":True}))
            plan=invoke("convert",s,"-o",d/"plan","--config",cfg,"--dry-run","--jpeg-quality",81)
            self.assertEqual(plan.returncode,0,plan.stderr)
            self.assertEqual(json.loads(plan.stdout)["settings"]["jpeg_quality"],81)
            self.assertFalse((d/"plan").exists())
            for fmt, endings in (("epub",("epub",)),("mobi",("mobi",)),("kfx",("kfx",)),("kfx+mobi",("kfx","mobi"))):
                out=d/fmt
                r=invoke("convert",s,"-o",out,"-f",fmt,"--config",cfg,"--force-color")
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertIn("1 added, 1 preserved",r.stderr)
                for e in endings:
                    f=out/f"Sample-24.{e}"
                    with f.open("rb") as fobj:
                        head=fobj.read(80)
                    self.assertEqual({"epub":head[:2],"kfx":head[:4],"mobi":head[60:68]}[e],
                                     {"epub":b"PK","kfx":b"CONT","mobi":b"BOOKMOBI"}[e])
                    if e=="epub":
                        with zipfile.ZipFile(f) as z:
                            text="".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(("nav.xhtml",".ncx")))
                            self.assertIn("Test chapter alpha",text)
                            self.assertIn("Manual bookmark",text)
                self.assertNotEqual(invoke("convert",s,"-o",out,"-f",fmt).returncode,0)
            self.assertEqual(before,{p: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs})
            cfg.write_text('{"splitter":1}')
            self.assertIn("non-native",invoke("convert",s,"-o",d/"bad","--config",cfg).stderr)

if __name__=="__main__":
    unittest.main()
