// Builds the 5 x 7 in pilot flyers into PDFs (page 1 front, page 2 back), a PNG of each side, and <name>_print.pdf for the printer:
// 5.25 x 7.25 in pages, a 1/8 in bleed on every edge (backgrounds and the corner sash run to the edge), trim at 5 x 7 in.
// The print PDF is flattened to 600 dpi (pdftoppm from poppler-utils, and Pillow), so every part of it, the soft shadows
// included, is over 300 dpi; the photos in img/ are 470+ dpi at their printed size.
//   node docs/flyer/build.js                 builds every flyer: pilot_flyer.html and draft_a.html and draft_c.html
//   node docs/flyer/build.js draft_c         builds one
// Needs Playwright with Chromium. The QR code (qr_home.svg) points at https://dugouttracer.shepherdsbaseball.org. To remake it:
//   pip install segno && python -c "import segno; segno.make('https://dugouttracer.shepherdsbaseball.org', error='q').save('docs/flyer/qr_home.svg', scale=10, border=0, dark='#12372c', light=None)"
// The screenshots in img/ are Long Beach State fall 2026 Trackman pages with every player name, the school's name and logo, and its home
// field's name and distances removed (owner, Dec 15 2026). Don't add named players.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const os = require('os');
function flatten(pdf) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'flyer-'));
  execFileSync('pdftoppm', ['-r', '600', '-png', pdf, path.join(tmp, 'p')]);
  execFileSync('python3', ['-c', `import sys, glob
from PIL import Image
pages = [Image.open(f).convert('RGB') for f in sorted(glob.glob(sys.argv[1] + '/p-*.png'))]
pages[0].save(sys.argv[2], 'PDF', resolution=600, save_all=True, append_images=pages[1:], quality=95, subsampling=0)`, tmp, pdf]);
  fs.rmSync(tmp, { recursive: true, force: true });
}
(async () => {
  const here = __dirname;
  const names = process.argv.slice(2).length ? process.argv.slice(2)
    : fs.readdirSync(here).filter(f => /^(pilot_flyer|draft_[a-z])\.html$/.test(f)).map(f => f.replace('.html', ''));
  const b = await chromium.launch();
  for (const name of names) {
    const pg = await b.newPage({ viewport: { width: 480, height: 672 }, deviceScaleFactor: 3 });
    await pg.goto('file://' + path.join(here, name + '.html'), { waitUntil: 'networkidle' });
    await pg.evaluate(() => document.fonts.ready);
    await pg.pdf({ path: path.join(here, name + '.pdf'), width: '5in', height: '7in', printBackground: true, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
    // Print copy with a 1/8 in bleed: a transparent 1/8 in border grows each page to 5.25 x 7.25 in without moving its content,
    // the background paints under the border, and clipping moves out to the border's edge.
    await pg.addStyleTag({ content: '@page{size:5.25in 7.25in;margin:0;} .page{width:5.25in;height:7.25in;border:.125in solid transparent;' +
      'background-origin:border-box;background-clip:border-box;overflow:clip;overflow-clip-margin:border-box;}' });
    await pg.pdf({ path: path.join(here, name + '_print.pdf'), width: '5.25in', height: '7.25in', printBackground: true, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
    flatten(path.join(here, name + '_print.pdf'));
    await pg.reload({ waitUntil: 'networkidle' });
    await pg.evaluate(() => document.fonts.ready);
    const pages = pg.locator('.page');
    await pages.nth(0).screenshot({ path: path.join(here, name + '_front.png') });
    await pages.nth(1).screenshot({ path: path.join(here, name + '_back.png') });
    await pg.close();
    console.log('built', name);
  }
  await b.close();
})();
