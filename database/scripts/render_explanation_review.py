"""Render existing originals for local visual review only; never product assets."""
import json
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2];RUN=ROOT/'database/generated/explanation-illustrations'
IDS=[19,144,334,378,379,380,504,539,540,541,574,611,642,644,645,646,652,653,669,670,671,672,673,674,675,697,717,742,743,744,745,903,926,927,928,929,937,973,974,987,1015,1024,1025,1046,433,443,446,449,956,1042,1129]


def main():
 aa={a['id']:a for a in json.loads((RUN/'inventory.json').read_text(encoding='utf8'))['artwork']}
 rendered={}
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  page=browser.new_page(viewport={'width':600,'height':360})
  for i in IDS:
   a=aa[i]
   if a['local_path'].endswith('.svg'):
    page.goto('http://127.0.0.1:5173/api/theory/illustrations/'+str(i));page.locator('svg').screenshot(path=str(RUN/f'svg-review-{i}.png'));rendered[i]=RUN/f'svg-review-{i}.png'
   else:rendered[i]=ROOT/a['local_path']
  browser.close()
 font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',18)
 for offset in range(0,len(IDS),24):
  sheet=Image.new('RGB',(2400,2400),'white');d=ImageDraw.Draw(sheet)
  for j,i in enumerate(IDS[offset:offset+24]):
   x,y=j%4*600,j//4*400;d.text((x+8,y+5),f'ART {i}',font=font,fill='black')
   with Image.open(rendered[i]) as im:
    im=im.convert('RGBA');bg=Image.new('RGBA',im.size,'white');bg.alpha_composite(im);im=bg.convert('RGB');im.thumbnail((580,355));sheet.paste(im,(x+10+(580-im.width)//2,y+35+(355-im.height)//2))
  sheet.save(RUN/f'expanded-alternatives-{offset//24+1}.jpg',quality=95)


if __name__=='__main__':main()
