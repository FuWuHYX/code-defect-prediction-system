<template>
  <div class="access-result">
    <el-result
      :icon="isForbidden ? Lock : CircleClose"
      :title="isForbidden ? '无权限访问该资源' : '资源不存在'"
      :sub-title="isForbidden
        ? '该资源不属于当前账号，或您没有访问权限。如有需要请联系管理员。'
        : '您访问的资源不存在或已被删除，请检查浏览器地址是否正确。'"
    >
      <template #extra>
        <el-button type="primary" :icon="Back" @click="goBack">返回上一页</el-button>
        <el-button :icon="HomeFilled" @click="goHome">回到首页</el-button>
      </template>
    </el-result>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { Back, CircleClose, HomeFilled, Lock } from '@element-plus/icons-vue'

/**
 * 按 ID 加载资源的统一兜底结果页：
 * - forbidden（HTTP 403）：无权限访问（如直访他人项目 / Commit）
 * - notFound（HTTP 404）：资源不存在或已被删除
 */
const props = defineProps({
  type: {
    type: String,
    required: true,
    validator: (v) => ['forbidden', 'notFound'].includes(v)
  }
})

const router = useRouter()
const isForbidden = computed(() => props.type === 'forbidden')

function goBack() {
  // 有浏览历史时回退，否则回首页，避免停留在异常地址
  if (window.history.length > 1) {
    router.back()
  } else {
    router.push('/dashboard')
  }
}

function goHome() {
  router.push('/dashboard')
}
</script>

<style scoped>
.access-result {
  display: flex;
  justify-content: center;
  padding: 48px 16px;
}

.access-result :deep(.el-result) {
  width: 100%;
  max-width: 560px;
  background: var(--el-bg-color, #fff);
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 12px;
}

.access-result :deep(.el-result__icon svg) {
  width: 72px;
  height: 72px;
}
</style>
