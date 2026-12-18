import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { AxiosInstance } from 'axios'

export const roles = {admin:'管理员',operator:'运营人员',viewer:'仅查看'}
export type Account = {name:string, role:keyof typeof roles}
export const user = ref<Account>()
export async function team(path:string, body?:unknown){
  const res=await fetch('/team/'+path,body?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }:{})
  const data=await res.json()
  if(!res.ok) throw Error(typeof data.detail==='string'?data.detail:'请检查账号格式和密码长度')
  return data
}
export function protect(api:AxiosInstance){
  if(import.meta.env.DEV)return
  api.interceptors.response.use(r=>r,e=>{
    if(e.response?.status===401 && user.value) location.reload()
    if(e.response?.status===403) ElMessage.warning('当前账号没有此操作权限，请联系管理员')
    return Promise.reject(e)
  })
}
