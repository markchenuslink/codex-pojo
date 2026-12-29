import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { AxiosInstance } from 'axios'

export const roles = {admin:'管理员',operator:'运营人员',viewer:'仅查看'}
export const grants={collect:'手动采集与续采',watch:'重点监测管理',selection:'选品与建议处理',listing:'云仓产品表制作与审核',export:'导出上架清单'}
export type Grant=keyof typeof grants
export type Account = {name:string, role:keyof typeof roles, permissions:Grant[]}
export function can(key:Grant){return user.value?.role==='admin'||!!user.value?.permissions?.includes(key)}
export const user = ref<Account>()
export async function team(path:string, body?:unknown){
  const res=await fetch('/team/'+path,body?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }:{})
  if(res.status===401 && user.value)location.reload()
  if(!res.headers.get('content-type')?.includes('application/json'))throw Error('账号服务未连接，请稍后重试')
  const data=await res.json()
  if(!res.ok) throw Error(typeof data.detail==='string'?data.detail:'请检查账号格式和密码长度')
  return data
}
export function protect(api:AxiosInstance){

  api.interceptors.response.use(r=>r,e=>{
    if(e.response?.status===401 && user.value) location.reload()
    if(e.response?.status===403) ElMessage.warning('当前账号没有此操作权限，请联系管理员')
    return Promise.reject(e)
  })
}
