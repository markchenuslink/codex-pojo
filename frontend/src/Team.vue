<script setup lang="ts">
import { ref,onMounted,onUnmounted } from 'vue'
import { team,user } from './team'
import App from './App.vue'
const name=ref(''), password=ref(''), confirm=ref('')
const ready=ref(false), empty=ref(false), local=ref(false), busy=ref(false), error=ref('')
let timer:number
async function check(){
  try{
    const state=await team('me')
    if(user.value && user.value.name!==state.user?.name) return location.reload()
    user.value=state.user
    empty.value=state.empty
    local.value=state.local
    ready.value=true
  }catch{error.value='连接失败，请刷新页面重试'}
}
onMounted(async()=>{await check();timer=window.setInterval(()=>{if(user.value)check()},60000)})
onUnmounted(()=>clearInterval(timer))
async function login(){
  if(empty.value && confirm.value!==password.value){error.value='两次输入的密码不一致';return}
  busy.value=true
  try{
    user.value=await team('login',{name:name.value.trim(),password:password.value})
    password.value=confirm.value=error.value=''
    empty.value=false
  }catch(e:any){error.value=e.message}
  finally{busy.value=false}
}
</script>
<template>
  <App v-if="user"/>
  <main v-else class="access">
    <form @submit.prevent="login">
      <div class="identity"><b>G</b> GIGA 选品中台</div>
      <h1>{{ready?(empty?'初始化管理员':'登录协作空间'):'正在连接…'}}</h1>
      <p v-if="empty && !local">请先在服务器上打开 https://127.0.0.1:8443 创建管理员账号。</p>
      <template v-else-if="ready">
        <p>{{empty?'首次设置仅限服务器本机，密码至少 12 位。':'使用管理员分配的内部账号登录。'}}</p>
        <label>账号<el-input v-model="name" required maxlength="32" autocomplete="username" placeholder="输入账号"/></label>
        <label>密码<el-input v-model="password" required show-password type="password" :autocomplete="empty?'new-password':'current-password'" placeholder="输入密码"/></label>
        <label v-if="empty">确认密码<el-input v-model="confirm" required type="password" autocomplete="new-password"/></label>
        <el-button type="primary" native-type="submit" :loading="busy">{{empty?'创建管理员并登录':'登录'}}</el-button>
      </template>
      <p v-if="error" role="alert">{{error}}</p>
    </form>
  </main>
</template>
<style scoped>
.access{min-height:100vh;display:grid;place-items:center;background:linear-gradient(130deg,#101f37,#214369);padding:20px}
form{width:min(410px,100%);border-radius:18px;padding:38px;background:white;box-shadow:0 24px 60px #05152740}
.identity{display:flex;align-items:center;gap:10px;font-weight:600}
.identity b{background:#2463df;color:white;border-radius:10px;padding:6px 12px;font-size:21px}
h1{font-size:24px;margin:28px 0 8px}p{color:#63738d;margin:0 0 24px}
label{display:block;margin-top:16px}.el-input{margin-top:7px;height:42px}
.el-button{margin-top:24px;width:100%;height:42px;background:#2463df}
[role=alert]{color:#b42318;margin:15px 0 0}
</style>
