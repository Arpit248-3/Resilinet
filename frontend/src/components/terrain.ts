// Procedural cartography for flood-v1. This artwork is context only.
// The interactive network is drawn separately using the snapshot's road IDs.
function draw() {
  let seed = 1729
  function rand() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
    return seed / 4294967296
  }
  const int = Math.round
  const paths: string[] = []
  function line(d: string, color: string, width: number, opacity = 1) {
    paths.push(
      '<path d="' +
        d +
        '" fill="none" stroke="' +
        color +
        '" stroke-width="' +
        width +
        '" opacity="' +
        opacity +
        '"/>',
    )
  }

  // Irregular nested elevation contours, woodland and farmland.
  for (let k = 0; k < 76; k++) {
    const cx = rand() * 1520 - 260,
      cy = rand() * 940 - 270,
      r = 48 + rand() * 135
    const phase = rand() * 6
    for (let level = 10; level > 0; level--) {
      let d = ''
      for (let j = 0; j < 66; j++) {
        const a = (j * Math.PI) / 32
        const t =
          ((r * level) / 10) *
          (1 +
            0.13 * Math.cos(3 * a + phase) +
            0.08 * Math.sin(6 * a + phase) +
            0.03 * Math.cos(10 * a + phase))
        d += (j ? 'L' : 'M') + int(cx + t * Math.cos(a)) + ' ' + int(cy + 0.76 * t * Math.sin(a))
      }
      if (level === 10)
        paths.push('<path d="' + d + 'Z" fill="' + (k % 3 ? '#163339' : '#243646') + '" opacity=".45"/>')
      line(d, '#587580', 0.7, 0.23)
    }
  }
  // Small settlement street grids with independent angles and block sizes.
  const clusters = [
    [125, 100, 137, -17],
    [360, 122, 140, 16],
    [688, 69, 115, 24],
    [345, 310, 100, -27],
    [750, 243, 108, 16],
    [552, 330, 98, -9],
    [885, 356, 130, 28],
    [945, 93, 84, -22],
    [61, 305, 66, -34],
    [515, 22, 71, 18],
    [222, 369, 67, 17],
    [237, 138, 54, -36],
    [867, 185, 66, -28],
    [595, 197, 65, -32],
  ]
  for (const [cx, cy, r, angle] of clusters) {
    paths.push('<g transform="translate(' + cx + ' ' + cy + ') rotate(' + angle + ')">')
    let streets = '',
      small = '',
      buildings = ''
    for (let i = -r; i < r; i += 10 + int(rand() * 10)) {
      const w = int(Math.sqrt(r * r - i * i) * (0.54 + rand() * 0.5))
      streets += 'M' + i + ' ' + -w + 'v' + w * 2
      for (let j = -w; j < w - 9; j += 8) {
        if (rand() > 0.42) buildings += 'M' + (i + 3) + ' ' + j + 'h' + (3 + int(rand() * 6))
      }
    }
    for (let j = -r; j < r; j += 9 + int(rand() * 8)) {
      const w = int(Math.sqrt(r * r - j * j) * (0.61 + rand() * 0.4))
      small += 'M' + -w + ' ' + j + 'h' + w * 2
    }
    line(buildings, '#34495b', 4, 0.7)
    line(streets, '#52687a', 1.5, 0.68)
    line(small, '#536679', 1.1, 0.7)
    line('M-' + r + ' 0H' + r + 'M0 -' + r + 'V' + r, '#64798a', 2.3, 0.78)
    paths.push('</g>')
  }
  for (const [cx, cy] of clusters) {
    for (let n = 0; n < 5; n++) {
      const x = int(cx + rand() * 480 - 240),
        y = int(cy + rand() * 290 - 145)
      const mid = int((x + cx) / 2),
        bend = int((y + cy) / 2 + rand() * 60 - 30)
      const d = 'M' + cx + ' ' + cy + ' Q' + mid + ' ' + cy + ' ' + mid + ' ' + bend + ' T' + x + ' ' + y
      line(d, '#152535', 3)
      line(d, '#647988', n === 0 ? 2 : 1.25, 0.73)
    }
  }
  const river =
    'M665 -300 C650 -90 438 -90 516 28 S431 118 466 170 S336 208 286 226 S235 338 125 340 S73 500 -210 578'
  const side = 'M461 153 C530 220 544 126 633 170 S745 160 823 131 S986 185 1068 66 S1179 165 1326 80'
  for (const [d, w] of [
    [river, 31],
    [side, 10],
  ] as const) {
    line(d, '#174459', w * 2.8, 0.52)
    line(d, '#14334a', w * 1.65, 0.78)
    line(d, '#306486', w + 3)
    line(d, '#1c476b', w)
    line(d, '#21537a', w * 0.65)
  }
  for (const d of [
    'M-90 176L64 108 125 108 222 61 257 2 314 -111',
    'M211 477L255 377 343 303 398 250 543 228 645 241 750 245 954 253 1072 180',
    'M-170 268Q158 120 274 176T426 115L563 104 688 69 797 89 983 16 1155 -10',
    'M808 -85L853 32 828 143 860 212 852 288 884 343 928 490',
    'M530 531L550 315 603 255 602 205 648 94 661 -103',
    'M42 -134L57 -14 114 46 125 108 64 227 101 301 85 372 174 432',
  ]) {
    line(d, '#122233', 6)
    line(d, '#657a8d', 3.1)
    line(d, '#42566a', 1.5)
  }
  return (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-220 -200 1440 800" width="2880" height="1600"><rect x="-220" y="-200" width="1440" height="800" fill="#1b2c3d"/>' +
    paths.join('') +
    '</svg>'
  )
}
let url: string
export function terrain() {
  return (url ??= URL.createObjectURL(new Blob([draw()], { type: 'image/svg+xml' })))
}
