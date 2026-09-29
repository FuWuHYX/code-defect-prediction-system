<template>
  <div class="page-container">
    <!-- 编辑态越权（403）/ 项目不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />
    <div v-else class="page-card form-card">
      <div class="page-card-header">
        <span class="page-card-title">{{ isEdit ? '编辑项目' : '新增项目' }}</span>
        <el-button :icon="Back" @click="goBack">返回列表</el-button>
      </div>

      <el-form
        ref="formRef"
        v-loading="loading"
        :model="form"
        :rules="rules"
        label-width="100px"
        class="project-form"
      >
        <el-form-item label="项目名称" prop="projectName">
          <el-input v-model="form.projectName" placeholder="请输入项目名称" maxlength="150" show-word-limit />
        </el-form-item>

        <el-form-item label="项目标识" prop="projectKey">
          <el-input
            v-model="form.projectKey"
            placeholder="请输入项目唯一标识，如 spring-petclinic"
            maxlength="100"
          />
        </el-form-item>

        <el-form-item label="项目描述" prop="description">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="请输入项目描述（选填）"
            maxlength="1000"
            show-word-limit
          />
        </el-form-item>

        <el-form-item label="开发语言" prop="language">
          <el-select v-model="form.language" placeholder="请选择开发语言" clearable filterable class="full-width">
            <el-option v-for="lang in LANGUAGE_OPTIONS" :key="lang" :label="lang" :value="lang" />
          </el-select>
        </el-form-item>

        <el-form-item label="仓库地址" prop="repositoryUrl">
          <el-input v-model="form.repositoryUrl" placeholder="请输入 Git 仓库地址" maxlength="500" />
        </el-form-item>

        <el-form-item label="仓库平台" prop="repositoryProvider">
          <el-select
            v-model="form.repositoryProvider"
            placeholder="请选择仓库平台"
            filterable
            class="full-width"
          >
            <el-option
              v-for="item in PROVIDER_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="默认分支" prop="defaultBranch">
          <el-input v-model="form.defaultBranch" placeholder="请输入默认分析分支，如 main" maxlength="100" />
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="submitting" @click="handleSubmit">
            {{ isEdit ? '保存修改' : '确认新增' }}
          </el-button>
          <el-button @click="goBack">取消</el-button>
        </el-form-item>
      </el-form>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Back } from '@element-plus/icons-vue'
import AccessResult from '@/components/AccessResult.vue'
import { getProjectDetail, createProject, updateProject } from '@/api/project'
import { PROVIDER_OPTIONS, LANGUAGE_OPTIONS } from '@/utils/dict'

const route = useRoute()
const router = useRouter()

const formRef = ref()
const loading = ref(false)
const submitting = ref(false)
// 编辑态按 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')

// 路由含 :id 时为编辑模式
const isEdit = computed(() => Boolean(route.params.id))

const defaultForm = () => ({
  projectName: '',
  projectKey: '',
  description: '',
  language: '',
  repositoryUrl: '',
  repositoryProvider: 'GIT',
  defaultBranch: 'main'
})

const form = reactive(defaultForm())

const rules = {
  projectName: [{ required: true, message: '项目名称不能为空', trigger: 'blur' }],
  projectKey: [
    { required: true, message: '项目标识不能为空', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_-]+$/,
      message: '仅支持字母、数字、下划线与连字符',
      trigger: 'blur'
    }
  ],
  repositoryUrl: [{ required: true, message: 'Git仓库地址不能为空', trigger: 'blur' }],
  defaultBranch: [{ required: true, message: '默认分支不能为空', trigger: 'blur' }]
}

async function loadDetail() {
  if (!isEdit.value) {
    return
  }
  loading.value = true
  try {
    // silent：403/404 由本页渲染结果页，不弹全局 toast；其余错误自行提示
    const res = await getProjectDetail(route.params.id, { silent: true })
    Object.assign(form, {
      projectName: res.data.projectName,
      projectKey: res.data.projectKey,
      description: res.data.description || '',
      language: res.data.language || '',
      repositoryUrl: res.data.repositoryUrl,
      repositoryProvider: res.data.repositoryProvider || 'GIT',
      defaultBranch: res.data.defaultBranch
    })
  } catch (e) {
    const status = e?.response?.status
    if (status === 403) {
      accessError.value = 'forbidden'
    } else if (status === 404) {
      accessError.value = 'notFound'
    } else {
      ElMessage.error(e?.response?.data?.message || '项目详情加载失败')
    }
  } finally {
    loading.value = false
  }
}

async function handleSubmit() {
  await formRef.value.validate()
  submitting.value = true
  try {
    if (isEdit.value) {
      await updateProject(route.params.id, { ...form })
      ElMessage.success('修改成功')
    } else {
      await createProject({ ...form })
      ElMessage.success('新增成功')
    }
    router.push('/projects')
  } finally {
    submitting.value = false
  }
}

function goBack() {
  router.push('/projects')
}

onMounted(loadDetail)
</script>

<style scoped>
.form-card {
  max-width: 760px;
}

.project-form {
  padding-top: 8px;
}

.full-width {
  width: 100%;
}
</style>
