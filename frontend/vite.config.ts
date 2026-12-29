import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  server: {
    host:'127.0.0.1', port:5173, strictPort:true, cors:false,
    proxy:{'^/(team|api|lowes)/':{target:'http://127.0.0.1:8173',changeOrigin:false}},
  },
  plugins: [vue(), {
    name:'local-account-gateway',
    configureServer(server){
      const windows=process.platform==='win32'
      const root=fileURLToPath(new URL('../', import.meta.url))
      server.middlewares.use((req,res,next)=>{
        if(!['127.0.0.1','::1','::ffff:127.0.0.1'].includes(req.socket.remoteAddress??'')){
          res.statusCode=403;res.end();return
        }
        next()
      })
      server.httpServer?.once('listening',()=>{
        const child=spawn(windows?'.venv/Scripts/python.exe':'.venv/bin/python',
          ['-m','backend.local_team'],{cwd:root,windowsHide:true,stdio:['pipe','inherit','inherit']})
        child.on('error',err=>server.config.logger.error(err.message))
        server.httpServer?.once('close',()=>child.stdin.end())
      })
    }
  }],
})
