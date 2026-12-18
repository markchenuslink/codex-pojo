<script setup lang="ts">
import {ref} from 'vue'
import {ElMessage} from 'element-plus'
import {roles,user,team,type Account} from './team'
type Member=Account & {enabled:number}
const open=ref(false), members=ref<Member[]>([]), logs=ref([]), tab=ref('成员')
const fresh=()=>({name:'',role:'viewer' as Account['role'],enabled:true,password:'',create:true})
const form=ref(fresh()),saving=ref(false)
async function manage(){
  try{
    const data=await team('manage')
    members.value=data.members
    logs.value=data.logs
    open.value=true
  }catch(e:any){ElMessage.error(e.message)}
}
async function save(){
  saving.value=true
  try{
    await team('member',form.value)
    if(form.value.name===user.value?.name)return location.reload()
    form.value=fresh()
    ElMessage.success('账号已保存')
    await manage()
  }catch(e:any){ElMessage.error(e.message)}
  finally{saving.value=false}
}
async function logout(){
  try{await team('logout',{});location.reload()}catch{ElMessage.error('退出失败，请重试')}
}
</script>
<template>
  <section v-if="user" class="account">
    <strong>{{user.name}}</strong> · {{roles[user.role]}}
    <div><el-button v-if="user.role==='admin'" link @click="manage">成员与日志</el-button><el-button link @click="logout">退出登录</el-button></div>
  </section>
  <el-dialog v-model="open" append-to-body title="协作管理" width="min(900px,95vw)" @closed="form=fresh()">
    <el-tabs v-model="tab">
      <el-tab-pane label="成员账号" name="成员">
        <h3>{{form.create?'添加成员':'编辑成员'}}</h3>
        <el-form inline @submit.prevent="save">
          <el-form-item label="账号"><el-input v-model="form.name" :disabled="!form.create" maxlength="32" style="width:170px"/></el-form-item>
          <el-form-item label="密码"><el-input v-model="form.password" type="password" autocomplete="new-password" show-password :placeholder="form.create?'至少 12 位':'留空保留原密码'" style="width:190px"/></el-form-item>
          <el-form-item label="角色"><el-select v-model="form.role" style="width:120px"><el-option v-for="(label,key) in roles" :key="key" :label="label" :value="key"/></el-select></el-form-item>
          <el-form-item label="启用"><el-switch v-model="form.enabled"/></el-form-item>
          <el-button type="primary" native-type="submit" :loading="saving">{{form.create?'添加账号':'保存并使旧登录失效'}}</el-button>
          <el-button v-if="!form.create" @click="form=fresh()">取消编辑</el-button>
        </el-form>
        <p>查看人员可浏览数据。运营人员还可发起采集、选品和制作产品表。系统设置、计划与删除仅限管理员。</p>
        <el-table :data="members" max-height="320">
          <el-table-column prop="name" label="账号"/>
          <el-table-column label="角色"><template #default="{row}">{{roles[(row as Member).role]}}</template></el-table-column>
          <el-table-column label="状态"><template #default="{row}">{{row.enabled?'正常':'已停用'}}</template></el-table-column>
          <el-table-column label="操作"><template #default="{row}"><el-button link type="primary" @click="form={...row,enabled:!!row.enabled,password:'',create:false}">编辑</el-button></template></el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="操作日志 · 最近 200 条" name="日志">
        <el-button @click="manage">刷新</el-button>
        <el-table :data="logs" max-height="460">
          <el-table-column prop="at" label="服务器时间" width="170"/>
          <el-table-column prop="name" label="账号" width="110"/>
          <el-table-column prop="ip" label="来源" width="135"/>
          <el-table-column prop="action" label="操作"/>
          <el-table-column prop="status" label="状态码" width="85"/>
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </el-dialog>
</template>
<style scoped>
.account{padding:12px;margin:12px 0 20px;border-radius:9px;background:#21334c;overflow-wrap:anywhere}
.account strong{color:white}.account div{margin-top:7px}.account .el-button{color:#a4c9ff}
</style>
