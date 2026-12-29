import {api} from './api'
export async function post(path:string,body:any,download=false){
 return api.post('/sheets/'+path,body,{responseType:download?'blob':'json'})
}
