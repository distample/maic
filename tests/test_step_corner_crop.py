import io,unittest,tempfile
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps
from maic import _frame_center as p
from maic._page_groups import _pages_from_file
class StepCornerTests(unittest.TestCase):
 def setUp(self):
  self.im=Image.new('RGB',(1115,1600),'black')
  draw=ImageDraw.Draw(self.im)
  draw.rectangle((0,1160,70,1599),fill='white')
  for t,b in ((65,580),(608,1159),(1182,1554)):
   draw.rectangle((83,t,1062,b),fill='white')
   draw.rectangle((87,t+4,1058,b-4),fill='#a0a0a0')
 def test_shared_native(self):
  for im in (self.im,ImageOps.mirror(self.im)):
   with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'page.png';im.save(f)
    plan=p.plan_corner_frame(im,(1400,1920),.8)
    self.assertIsNotNone(plan);self.assertIsNone(plan[-1])
    results=_pages_from_file(str(f),'page.png',canvas=(1400,1920),resize=True,crop=True,margin_pct=.8)
    self.assertEqual(len(results),1)
    final=Image.open(io.BytesIO(results[0]['data'])).convert('L')
    self.assertEqual(final.height,1920);self.assertLess(final.width,1400)
    row=final.crop((0,400,final.width,401)).point(lambda a:255 if a>75 else 0)
    l,_,r,_=row.getbbox()
    self.assertLessEqual(abs(l+r-final.width),3)
    self.assertTrue(max(final.getpixel((0,1900)),final.getpixel((final.width-1,1900)))>245)
 def test_negative_open_edge(self):
  ImageDraw.Draw(self.im).rectangle((0,0,30,750),fill='white')
  fit=p.plan_corner_frame(self.im,(1400,1920),.8)
  self.assertTrue(fit is None or fit[-1] is not None)
