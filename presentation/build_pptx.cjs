// Build companion PPTX from FigCraft 1920x1080 exports (full-bleed slides) + speaker_notes.json
const fs = require('fs');
const path = require('path');
const PptxGenJS = require('C:/Users/ABE9/AppData/Local/Temp/pptxbuild/node_modules/pptxgenjs');

const dir = 'F:/Audio/jazzamb-v3/presentation';
const exp = path.join(dir, 'export');
const files = fs.readdirSync(exp).filter(f => f.endsWith('.png')).sort();
const notesObj = JSON.parse(fs.readFileSync(path.join(dir, 'speaker_notes.json'), 'utf8'));
const notes = files.map(f => notesObj[f.slice(0, 2)] || '');

const pptx = new PptxGenJS();
pptx.layout = 'LAYOUT_16x9';
pptx.theme = { headFontFace: 'MiSans', bodyFontFace: 'MiSans' };
pptx.author = 'JazzAmbient v3 课程汇报';
pptx.title = 'Juke · 为这间房即兴 — JazzAmbient v3 课程汇报';

files.forEach((f, i) => {
  const slide = pptx.addSlide();
  slide.addImage({ path: path.join(exp, f), x: 0, y: 0, w: 10, h: 5.625, altText: f.replace('.png', '') });
  if (notes[i]) slide.addNotes(notes[i]);
});

pptx.writeFile({ fileName: path.join(dir, 'jazzamb-v3-course-deck.pptx') }).then(fn => {
  console.log('wrote', fn, 'slides', files.length);
});
