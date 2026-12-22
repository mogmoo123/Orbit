type Point = {x:number, y:number, z:number}

// Coordinates are in Å. Perspective, screen resolution and zoom never enter this calculation.
export function distance(a:Point, b:Point) {
  return Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z)
}

// Use the surface depth at the cursor, not the projected distance to a sphere's centre.
export function pickAtom(points:(Point & {r:number})[], x:number, y:number, tolerance:number) {
  let hit = -1, front = -Infinity, gap = tolerance
  for (let i=0; i<points.length; i++) {
    const p = points[i]
    const d2 = (p.x-x)**2 + (p.y-y)**2
    if (d2 <= p.r*p.r) {
      const depth = p.z + Math.sqrt(p.r*p.r-d2)
      if (depth > front) { hit = i; front = depth }
    } else if (front === -Infinity && d2 < (p.r+gap)**2) {
      hit = i
      gap = Math.sqrt(d2)-p.r
    }
  }
  return hit
}

// Public scale is the length of an in-plane segment in this orthographic view.
export function scaleBar(pixelsPerAngstrom:number, maxWidth:number) {
  if (!(pixelsPerAngstrom > 0 && maxWidth > 0 && Number.isFinite(pixelsPerAngstrom))) return null
  const target = maxWidth/pixelsPerAngstrom
  const unit = 10**Math.floor(Math.log10(target))
  const length = (target >= 5*unit ? 5 : target >= 2*unit ? 2 : 1)*unit
  return { width:length*pixelsPerAngstrom, angstrom:Number(length.toPrecision(3)) }
}

// dx/dy are screen fractions. Keep the pointer (or two-finger midpoint) over
// the same molecular coordinate as the camera zooms.
export function panZoom<T extends {x:number, y:number, zoom:number}>(v:T, dx:number, dy:number,
  factor=1, anchorX=0, anchorY=0) {
  const zoom = Math.max(.15, Math.min(24,v.zoom*factor))
  const ratio = zoom/v.zoom
  return {...v, zoom, x:anchorX+(v.x-anchorX)*ratio+dx, y:anchorY+(v.y-anchorY)*ratio+dy}
}
