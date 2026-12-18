export type Ranges = Record<string,{min?:number|null,max?:number|null}>
export function inRanges(row:any, ranges:Ranges) {
  return Object.entries(ranges).every(([path,{min,max}])=>{
    if(min==null && max==null)return true
    const value=read(row,path)
    return value!=null && (min==null || value>=min) && (max==null || value<=max)
  })
}
function read(row:any,path:string){
  return path.split('.').reduce((obj,key)=>obj?.[key],row)
}
export function compareBy(a:any,b:any,key:string,ascending:boolean){
  const x=read(a,key),y=read(b,key)
  if(x==null || y==null)return Number(x==null)-Number(y==null)
  const order=typeof x==='number' && typeof y==='number'?x-y:String(x).localeCompare(String(y),'zh',{numeric:true})
  return ascending?order:-order
}
export async function removeMembers(ids:string[],remove:(id:string)=>Promise<unknown>,progress:()=>void){
  const failed:string[]=[]
  for(const id of new Set(ids)){
    try{await remove(id)}catch{failed.push(id)}
    progress()
  }
  return failed
}
