import axios from 'axios'
import { protect } from './team'
export const api = axios.create({baseURL:'/api'})
protect(api)
