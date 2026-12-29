<script setup lang="ts">
import NodeManager from './NodeManager.vue'
import {ref,computed} from 'vue'
import {ElMessage} from 'element-plus'
import {roles,user,team,grants,type Grant,type Account} from './team'
type Member=Account & {enabled:number}
const open=ref(false), members=ref<Member[]>([]), logs=ref([]), tab=ref('成员')
const search=ref('')
const filtered=computed(()=>members.value.filter(m=>m.name.toLowerCase().includes(search.value.trim().toLowerCase())))
const fresh=()=>({permissions:Object.keys(grants) as Grant[],name:'',role:'viewer' as Account['role'],enabled:true,password:'',create:true})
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
  if(saving.value)return
  form.value.name=form.value.name.trim()
  if(!/^[a-zA-Z0-9_.一-龥-]{1,32}$/.test(form.value.name))return ElMessage.warning('账号限 1 至 32 个汉字、字母、数字、点、下划线或连字符')
  if((form.value.create||form.value.password)&&form.value.password.length<12)return ElMessage.warning('密码至少 12 位')
  saving.value=true
  try{
    await team('member',{...form.value,permissions:form.value.role==='operator'?form.value.permissions:[]})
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
    <NodeManager v-if="user.role==='admin'"/>
    <div><el-button v-if="user.role==='admin'" link @click="manage">账号与权限</el-button><el-button link @click="logout">退出登录</el-button></div>
  </section>
  <el-dialog v-model="open" append-to-body title="账号与权限管理" width="min(980px,95vw)" @closed="form=fresh()">
    <el-tabs v-model="tab">
      <el-tab-pane label="成员账号" name="成员">
        <h3>{{form.create?'添加成员':'编辑成员'}}</h3>
        <el-form inline @submit.prevent="save">
          <el-form-item label="账号"><el-input v-model="form.name" :disabled="!form.create" autocomplete="off" maxlength="32" style="width:170px"/></el-form-item>
          <el-form-item label="密码"><el-input v-model="form.password" maxlength="128" type="password" autocomplete="new-password" show-password :placeholder="form.create?'至少 12 位':'留空保留原密码'" style="width:190px"/></el-form-item>
          <el-form-item label="角色"><el-select v-model="form.role" :disabled="!form.create && form.name===user?.name" style="width:120px"><el-option v-for="(label,key) in roles" :key="key" :label="label" :value="key"/></el-select></el-form-item>
          <el-form-item label="启用"><el-switch v-model="form.enabled" :disabled="!form.create && form.name===user?.name"/></el-form-item>
          <div class="rights">
            <strong>操作权限</strong>
            <el-checkbox-group v-if="form.role==='operator'" v-model="form.permissions">
              <el-checkbox v-for="(label,key) in grants" :key="key" :value="key">{{label}}</el-checkbox>
            </el-checkbox-group>
            <span v-else>{{form.role==='admin'?'全部业务操作、账号管理、计划设置和删除':'仅浏览业务数据，不能更改记录'}}</span>
          </div>
          <el-button type="primary" native-type="submit" :loading="saving">{{form.create?'添加账号':'保存并使旧登录失效'}}</el-button>
          <el-button v-if="!form.create" @click="form=fresh()">取消编辑</el-button>
        </el-form>
        <p>运营人员仅获得勾选的操作权限，未勾选时只能查看。保存修改后，该成员需重新登录。</p>
        <div class="tools"><el-input v-model="search" clearable placeholder="搜索成员账号" style="width:220px"/><span>共 {{members.length}} 人</span><el-button @click="manage">刷新</el-button></div>
        <el-table :data="filtered" max-height="320">
          <el-table-column prop="name" label="账号"/>
          <el-table-column label="角色"><template #default="{row}">{{roles[(row as Member).role]}}</template></el-table-column>
          <el-table-column label="操作权限" min-width="200"><template #default="{row}">{{row.role==='admin'?'全部权限':(row as Member).permissions.map(k=>grants[k]).join('、')||'仅查看'}}</template></el-table-column>
          <el-table-column label="状态"><template #default="{row}">{{row.enabled?'正常':'已停用'}}</template></el-table-column>
          <el-table-column label="操作"><template #default="{row}"><el-button link type="primary" @click="form={...row,permissions:[...row.permissions],enabled:!!row.enabled,password:'',create:false}">编辑</el-button></template></el-table-column>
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
.rights{background:#f3f7fc;padding:14px 18px;margin-bottom:16px;border-radius:10px;color:#385577}
.rights strong{margin-right:18px}.tools{display:flex;align-items:center;gap:14px;margin-bottom:12px}.tools span{margin-right:auto}
.account{padding:12px;margin:12px 0 20px;border-radius:9px;background:#21334c;overflow-wrap:anywhere}
.account strong{color:white}.account div{margin-top:7px}.account .el-button{color:#a4c9ff}
</style>
