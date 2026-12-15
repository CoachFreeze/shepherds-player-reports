// Builds the 5 x 7 in pilot flyers into PDFs (page 1 front, page 2 back) and a PNG of each side.
//   node docs/flyer/build.js                 builds every flyer: pilot_flyer.html and draft_a.html and draft_c.html
//   node docs/flyer/build.js draft_c         builds one
// Needs Playwright with Chromium. The QR code (qr_home.svg) points at https://dugouttracer.shepherdsbaseball.org. To remake it:
//   pip install segno && python -c "import segno; segno.make('https://dugouttracer.shepherdsbaseball.org', error='q').save('docs/flyer/qr_home.svg', scale=10, border=0, dark='#12372c', light=None)"
// The screenshots in img/ are Long Beach State fall 2026 Trackman pages with every player name, the school's name and logo, and its home
// field's name and distances removed (owner, Dec 15 2026). Don't add named players.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');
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
    const pages = pg.locator('.page');
    await pages.nth(0).screenshot({ path: path.join(here, name + '_front.png') });
    await pages.nth(1).screenshot({ path: path.join(here, name + '_back.png') });
    await pg.close();
    console.log('built', name);
  }
  await b.close();
})();
