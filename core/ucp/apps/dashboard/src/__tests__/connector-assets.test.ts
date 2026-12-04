import { CONNECTOR_BRAND_MARKS } from '@soopa/ip-ui';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

const PUBLIC_CONNECTOR_SVGS = import.meta.glob<string>('../../public/assets/connectors/*.svg', {
  query: '?raw',
  import: 'default',
  eager: true,
});

function normalizeSvgMarkup(svg: string): string {
  return svg
    .replace(/\s+aria-hidden="true"/g, '')
    .replace(/\s+/g, ' ')
    .replace(/>\s+</g, '><')
    .replace(/<([a-zA-Z0-9-]+)([^>]*?)><\/\1>/g, '<$1$2/>')
    .replace(/\s+\/>/g, '/>')
    .trim();
}

describe('Dashboard static connector SVG assets', () => {
  it('mirrors every built-in CONNECTOR_BRAND_MARKS entry with exact SVG parity', () => {
    const expectedIds = Object.keys(CONNECTOR_BRAND_MARKS).sort();
    const diskEntries = Object.entries(PUBLIC_CONNECTOR_SVGS).map(([filePath, rawSvg]) => ({
      filename: filePath.split('/').pop() ?? filePath,
      rawSvg,
    }));

    const diskFiles = diskEntries.map((entry) => entry.filename).sort();
    expect(diskFiles).toEqual(expectedIds.map((id) => `${id}.svg`));

    const diskByFilename = new Map(diskEntries.map((entry) => [entry.filename, entry.rawSvg]));

    for (const appId of expectedIds) {
      const mark = CONNECTOR_BRAND_MARKS[appId];
      const expectedSvg = normalizeSvgMarkup(renderToStaticMarkup(mark.render()));
      const rawDiskSvg = diskByFilename.get(`${appId}.svg`) ?? '';
      const diskSvg = normalizeSvgMarkup(rawDiskSvg);

      expect(diskSvg).toBe(expectedSvg);
    }
  });
});
