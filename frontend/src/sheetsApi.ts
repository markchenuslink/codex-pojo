import {api} from './api'
let endpoint:Promise<string>|undefined
async function discover(){
 if(import.meta.env.PROD)return '/api'
 for(const port of [8000,8003]){
  const baseURL='http://127.0.0.1:'+port+'/api'
  try{
   const {data}=await api.post('/sheets/review/settings',{},{baseURL,timeout:5000})
   if(data.provider)return baseURL
  }catch{ /* running previous release */ }
 }
 throw Error('产品表服务未连接')
}
export async function post(path:string,body:any,download=false){
 try{
  endpoint??=discover()
  return await api.post('/sheets/'+path,body,{baseURL:await endpoint,responseType:download?'blob':'json'})
 }catch(e:any){
  if(!e.response)endpoint=undefined
  throw e
 }
}
