import axios from 'axios'

// During upgrades the existing server may still be serving the previous API.
import { protect } from './team'
const standard = import.meta.env.PROD ? '/api' : 'http://127.0.0.1:8000/api'
const upgraded = 'http://127.0.0.1:8001/api'
let endpoint: Promise<string> | undefined
const discover = () => axios.get(standard + '/competitors/monitor', {timeout:4000,params:{giga_category:'__probe__'}})
  .then(()=>standard).catch(async () => {
    const spec = await axios.get('http://127.0.0.1:8001/openapi.json',{timeout:4000})
    if (!spec.data.paths?.['/api/competitors/monitor']) throw Error('请启动新版采集服务')
    return upgraded
  })
export const api = axios.create({baseURL:standard})
protect(api)
api.interceptors.request.use(async config => {
  if (import.meta.env.DEV && config.url?.startsWith('/competitors')) {
    endpoint ??= discover().catch(error => { endpoint = undefined; throw error })
    config.baseURL = await endpoint
  }
  return config
})
api.interceptors.response.use(response => response, error => {
  if (error.config?.url?.startsWith('/competitors') &&
      (!error.response || error.response.status === 404)) endpoint = undefined
  return Promise.reject(error)
})
