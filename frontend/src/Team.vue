<script setup lang="ts">
import { ref,onMounted,onUnmounted } from 'vue'
import { team,user } from './team'
import App from './App.vue'
const name=ref(''), password=ref(''), confirm=ref('')
const ready=ref(false), empty=ref(false), local=ref(false), busy=ref(false), error=ref('')
let timer:number
async function check(){
  if(!ready.value)error.value=""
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
  if(busy.value)return
  if(!name.value.trim()||!password.value){error.value='请输入账号和密码';return}
  if(empty.value && password.value.length<12){error.value='密码至少 12 位';return}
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
      <h1>{{ready?(empty?'初始化管理员':'登录选品中台'):(error?'账号服务不可用':'正在连接…')}}</h1>
      <p v-if="empty && !local">请先在服务器上打开 https://127.0.0.1:8443 创建管理员账号。</p>
      <template v-else-if="ready">
        <p>{{empty?'首次设置仅限服务器本机，密码至少 12 位。':'使用管理员分配的内部账号登录。'}}</p>
        <label>账号<el-input v-model="name" autofocus required maxlength="32" autocomplete="username" placeholder="输入账号"/></label>
        <label>密码<el-input v-model="password" required show-password maxlength="128" type="password" :autocomplete="empty?'new-password':'current-password'" placeholder="输入密码"/></label>
        <label v-if="empty">确认密码<el-input v-model="confirm" required maxlength="128" type="password" autocomplete="new-password"/></label>
        <el-button type="primary" native-type="submit" :loading="busy">{{empty?'创建管理员并登录':'登录'}}</el-button>
      </template>
      <el-button v-if="!ready && error" @click="check">重新连接</el-button>
      <p v-if="ready && !empty" class="help">忘记密码或账号已停用？请联系管理员。</p>
      <p v-if="error" role="alert">{{error}}</p>
    </form>
  </main>
</template>
<style scoped>
.help{font-size:13px;text-align:center;margin:18px 0 0}.access{min-height:100vh;display:grid;place-items:center;background:linear-gradient(130deg,#0c1c35,#20517b);padding:20px}
form{width:min(410px,100%);border-radius:18px;padding:38px;background:white;box-shadow:0 24px 60px #05152740}
.identity{display:flex;align-items:center;gap:10px;font-weight:600}
.identity b{background:#2463df;color:white;border-radius:10px;padding:6px 12px;font-size:21px}
h1{font-size:24px;margin:28px 0 8px}p{color:#63738d;margin:0 0 24px}
label{display:block;margin-top:16px}.el-input{margin-top:7px;height:42px}
.el-button{margin-top:24px;width:100%;height:42px;background:#2463df}
[role=alert]{color:#b42318;margin:15px 0 0}
</style>
