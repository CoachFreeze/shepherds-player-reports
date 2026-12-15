// Builds the 5 x 7 in pilot flyer (pilot_flyer.html) into pilot_flyer.pdf (page 1 front, page 2 back) and a PNG of each side.
//   node docs/flyer/build.js        (needs Playwright with Chromium)
// The QR code (qr_home.svg) points at https://dugouttracer.shepherdsbaseball.org. To remake it:
//   pip install segno && python -c "import segno; segno.make('https://dugouttracer.shepherdsbaseball.org', error='q').save('docs/flyer/qr_home.svg', scale=10, border=0, dark='#12372c', light=None)"
const path = require('path');
const { chromium } = require('playwright');
(async () => {
  const here = __dirname;
  const b = await chromium.launch();
  const pg = await b.newPage({ viewport: { width: 480, height: 672 }, deviceScaleFactor: 3 });
  await pg.goto('file://' + path.join(here, 'pilot_flyer.html'), { waitUntil: 'networkidle' });
  await pg.evaluate(() => document.fonts.ready);
  await pg.pdf({ path: path.join(here, 'pilot_flyer.pdf'), width: '5in', height: '7in', printBackground: true, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
  const pages = pg.locator('.page');
  await pages.nth(0).screenshot({ path: path.join(here, 'pilot_flyer_front.png') });
  await pages.nth(1).screenshot({ path: path.join(here, 'pilot_flyer_back.png') });
  await b.close();
})();
