export type Sample={day:string,price:number,rating:number,reviews:number}
export function calendar(samples:Sample[],length:number,today:Date){
  const byDay=new Map(samples.map(s=>[s.day,s]))
  return Array.from({length},(_,i)=>{
    const date=new Date(today)
    date.setDate(today.getDate()+i+1-length)
    const day=[date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-')
    return {day,sample:byDay.get(day)}
  })
}
export function series(days:ReturnType<typeof calendar>,key:Exclude<keyof Sample,'day'>){
  const values=days.map(d=>d.sample?.[key])
  const valid=values.filter((v):v is number=>v!=null)
  const min=Math.min(...valid),max=Math.max(...valid)
  return values.map((value,i)=>value==null?null:{
    value,x:(i+.5)*100/days.length,y:max===min?50:85-70*(value-min)/(max-min)
  })
}
