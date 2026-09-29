<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">用户管理</span>
        <el-button type="primary" size="small" @click="openCreate">
          <el-icon><Plus /></el-icon>
          新增用户
        </el-button>
      </div>

      <!-- 筛选区 -->
      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item label="用户名">
          <el-input
            v-model="query.username"
            placeholder="用户名 / 昵称"
            :prefix-icon="Search"
            clearable
            class="filter-input"
            @keyup.enter="handleSearch"
            @clear="handleSearch"
          />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="query.role" placeholder="全部角色" clearable class="filter-select" @change="handleSearch">
            <el-option label="管理员 ADMIN" value="ADMIN" />
            <el-option label="普通用户 USER" value="USER" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="query.status" placeholder="全部状态" clearable class="filter-select" @change="handleSearch">
            <el-option label="启用" :value="1" />
            <el-option label="禁用" :value="0" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
          <el-button :icon="Refresh" @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="records" v-loading="loading" border stripe>
        <el-table-column label="头像" width="70" align="center">
          <template #default="{ row }">
            <el-avatar :size="32" :src="row.avatar || undefined">
              <el-icon><UserFilled /></el-icon>
            </el-avatar>
          </template>
        </el-table-column>
        <el-table-column label="用户名" prop="username" min-width="110" sortable show-overflow-tooltip />
        <el-table-column label="昵称" min-width="110" show-overflow-tooltip>
          <template #default="{ row }">{{ row.nickname || '--' }}</template>
        </el-table-column>
        <el-table-column label="邮箱" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.email || '--' }}</template>
        </el-table-column>
        <el-table-column label="手机号" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.phone || '--' }}</template>
        </el-table-column>
        <el-table-column label="性别" width="80" align="center">
          <template #default="{ row }">
            <el-tag :type="genderMeta(row.gender).type" size="small" effect="light">
              {{ genderMeta(row.gender).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="角色" prop="role" width="110" align="center" sortable>
          <template #default="{ row }">
            <el-tag :type="row.role === 'ADMIN' ? 'danger' : 'info'" size="small" effect="plain">
              {{ row.role === 'ADMIN' ? '管理员' : '用户' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" prop="status" width="90" align="center" sortable>
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'warning'" size="small" effect="light">
              {{ row.status === 1 ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" prop="createTime" width="170" align="center" sortable>
          <template #default="{ row }">{{ formatTime(row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="230" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="openEdit(row)">编辑</el-button>
            <el-button
              v-if="row.id !== currentUserId"
              :type="row.status === 1 ? 'warning' : 'success'"
              link
              size="small"
              @click="toggleStatus(row)"
            >
              {{ row.status === 1 ? '禁用' : '启用' }}
            </el-button>
            <el-button
              v-if="row.id !== currentUserId"
              type="danger"
              link
              size="small"
              @click="handleDelete(row)"
            >删除</el-button>
            <el-tag v-else size="small" type="info" effect="plain">当前账号</el-tag>
          </template>
        </el-table-column>
      </el-table>

      <!-- 分页 -->
      <div class="pagination-bar">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="loadPage()"
          @size-change="loadPage(1)"
        />
      </div>
    </div>

    <!-- 新增 / 编辑弹窗 -->
    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑用户' : '新增用户'"
      width="480px"
      destroy-on-close
    >
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="80px">
        <!-- 字段顺序与个人主页「基本资料」保持一致：头像 → 昵称 → 账号 → 邮箱 → 性别；
             弹窗专有字段（密码、角色、状态）就近归位：密码紧随账号，角色/状态置末 -->
        <el-form-item label="头像" class="avatar-form-item">
          <div class="avatar-editor">
            <el-avatar :size="48" :src="form.avatar || undefined">
              <el-icon><UserFilled /></el-icon>
            </el-avatar>
            <el-upload
              :show-file-list="false"
              accept=".png,.jpg,.jpeg,.gif,.webp"
              :http-request="handleUploadAvatar"
            >
              <el-button size="small" :loading="uploadingAvatar">上传图片</el-button>
            </el-upload>
          </div>
        </el-form-item>
        <el-form-item label="头像地址">
          <el-input v-model="form.avatar" placeholder="外链 URL，或上传后自动填入" clearable />
        </el-form-item>
        <el-form-item label="昵称" prop="nickname">
          <el-input v-model="form.nickname" placeholder="显示昵称" />
        </el-form-item>
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="form.username"
            :disabled="Boolean(editingId)"
            placeholder="登录用户名（创建后不可修改）"
          />
        </el-form-item>
        <el-form-item v-if="!editingId" label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="8~64 位，不使用常见弱密码"
          />
        </el-form-item>
        <el-form-item v-else label="重置密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="留空表示不修改密码"
          />
        </el-form-item>
        <el-form-item label="邮箱" prop="email">
          <el-input v-model="form.email" placeholder="user@example.com" />
        </el-form-item>
        <el-form-item label="手机号" prop="phone">
          <el-input v-model="form.phone" maxlength="11" placeholder="11 位中国大陆手机号" />
        </el-form-item>
        <el-form-item label="性别" prop="gender">
          <el-radio-group v-model="form.gender">
            <el-radio :value="0">未知</el-radio>
            <el-radio :value="1">男</el-radio>
            <el-radio :value="2">女</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="角色" prop="role">
          <el-select v-model="form.role" style="width: 100%">
            <el-option label="管理员 ADMIN" value="ADMIN" />
            <el-option label="普通用户 USER" value="USER" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio :label="1">启用</el-radio>
            <el-radio :label="0">禁用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Search, UserFilled } from '@element-plus/icons-vue'
import { createUser, deleteUser, getUserPage, setUserStatus, updateUser } from '@/api/user'
import { uploadAvatar } from '@/api/auth'
import { checkPassword, genderMeta, isMobilePhone } from '@/utils/dict'
import { useUserStore } from '@/stores/user'

const userStore = useUserStore()
const currentUserId = computed(() => userStore.userInfo?.id ?? null)

const loading = ref(false)
const saving = ref(false)
const records = ref([])
const total = ref(0)

const query = reactive({
  page: 1,
  size: 10,
  username: '',
  role: '',
  status: null
})

const dialogVisible = ref(false)
const editingId = ref(null)
const formRef = ref()
const uploadingAvatar = ref(false)
const form = reactive({
  username: '',
  password: '',
  nickname: '',
  email: '',
  phone: '',
  avatar: '',
  gender: 0,
  role: 'USER',
  status: 1
})

const formRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [
    {
      validator: (rule, value, callback) => {
        if (!editingId.value && !value) return callback(new Error('请输入初始密码'))
        if (value) {
          const msg = checkPassword(value)
          if (msg) return callback(new Error(msg))
        }
        callback()
      },
      trigger: 'blur'
    }
  ],
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
  phone: [
    {
      validator: (rule, value, callback) => {
        if (!value) return callback()
        if (!isMobilePhone(value)) return callback(new Error('请输入正确的 11 位手机号（1 开头）'))
        callback()
      },
      trigger: 'blur'
    }
  ],
  role: [{ required: true, message: '请选择角色', trigger: 'change' }]
}

function formatTime(t) {
  if (!t) return '--'
  return String(t).replace('T', ' ').slice(0, 19)
}

async function loadPage(page) {
  if (page) query.page = page
  loading.value = true
  try {
    const res = await getUserPage({
      page: query.page,
      size: query.size,
      username: query.username || undefined,
      role: query.role || undefined,
      status: query.status ?? undefined
    })
    if (res.code === 200 && res.data) {
      records.value = res.data.records || []
      total.value = res.data.total || 0
    }
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  query.page = 1
  loadPage()
}

function handleReset() {
  query.username = ''
  query.role = ''
  query.status = null
  query.page = 1
  loadPage()
}

/** 头像上传：调 /api/users/avatar，成功后回填 URL（保存后生效） */
async function handleUploadAvatar({ file }) {
  uploadingAvatar.value = true
  try {
    const fd = new FormData()
    fd.append('file', file)
    const res = await uploadAvatar(fd)
    if (res.code === 200 && res.data?.url) {
      form.avatar = res.data.url
      ElMessage.success('头像已上传，保存后生效')
    }
  } finally {
    uploadingAvatar.value = false
  }
}

function openCreate() {
  editingId.value = null
  Object.assign(form, {
    username: '',
    password: '',
    nickname: '',
    email: '',
    phone: '',
    avatar: '',
    gender: 0,
    role: 'USER',
    status: 1
  })
  dialogVisible.value = true
}

function openEdit(row) {
  editingId.value = row.id
  Object.assign(form, {
    username: row.username,
    password: '',
    nickname: row.nickname || '',
    email: row.email || '',
    phone: row.phone || '',
    avatar: row.avatar || '',
    gender: row.gender ?? 0,
    role: row.role,
    status: row.status
  })
  dialogVisible.value = true
}

async function handleSave() {
  await formRef.value.validate()
  saving.value = true
  try {
    // 空串表示清空该字段（后端按「显式传入即更新」处理）；不能用 undefined（JSON 序列化会丢键，导致无法清空）
    const payload = {
      username: form.username,
      nickname: form.nickname,
      email: form.email,
      phone: form.phone,
      avatar: form.avatar,
      gender: form.gender,
      role: form.role,
      status: form.status
    }
    let res
    if (editingId.value) {
      if (form.password) payload.password = form.password
      res = await updateUser(editingId.value, payload)
    } else {
      payload.password = form.password
      res = await createUser(payload)
    }
    if (res.code === 200) {
      ElMessage.success(editingId.value ? '用户已更新' : '用户已创建')
      dialogVisible.value = false
      loadPage()
    }
  } finally {
    saving.value = false
  }
}

async function toggleStatus(row) {
  if (row.id === currentUserId.value) {
    ElMessage.warning('不能禁用当前登录账号')
    return
  }
  const target = row.status === 1 ? 0 : 1
  const res = await setUserStatus(row.id, target)
  if (res.code === 200) {
    ElMessage.success(target === 1 ? '已启用' : '已禁用')
    loadPage()
  }
}

async function handleDelete(row) {
  if (row.id === currentUserId.value) {
    ElMessage.warning('不能删除当前登录账号')
    return
  }
  await ElMessageBox.confirm(
    `确定删除用户「${row.username}」吗？删除后不可恢复登录。`,
    '删除确认',
    { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
  )
  const res = await deleteUser(row.id)
  if (res.code === 200) {
    ElMessage.success('已删除')
    loadPage()
  }
}

onMounted(() => loadPage())
</script>

<style scoped>
.filter-form {
  margin-bottom: 4px;
}

.filter-input {
  width: 200px;
}

.filter-select {
  width: 150px;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.avatar-editor {
  display: flex;
  align-items: center;
  gap: 12px;
}

/* 头像行内容高 48px，label 与头像垂直居中（class 直接在 el-form-item 根上，无需穿透） */
.avatar-form-item {
  align-items: center;
}
</style>
