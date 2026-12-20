export function StartFinish({points,size=56,width=11}:{points:[number,number][];size?:number;width?:number}){
  const a=points[0], b=points[points.length-1]
  const cx=(a[0]+b[0])/2, cy=(a[1]+b[1])/2
  const ref=points[2]??a
  const angle=Math.atan2(ref[1]-a[1], ref[0]-a[0]) + Math.PI/2
  const rows=2, cols=Math.max(2,Math.round(size/6))
  const cell=size/cols
  const rects=[]
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
    const x=-size/2+c*cell
    const y=-width/2+r*width/rows
    rects.push(<rect key={`${r}-${c}`} x={x} y={y} width={cell} height={width/rows}
      fill={((r+c)%2===0)?'#fff':'#111'}/>)
  }
  return <g className="startFinish" transform={`translate(${cx},${cy}) rotate(${angle*180/Math.PI})`}
    aria-hidden="true" pointerEvents="none">
    {rects}
    <rect x={-size/2} y={-width/2} width={size} height={width} fill="none" stroke="#111" strokeWidth="2.5"/>
  </g>
}