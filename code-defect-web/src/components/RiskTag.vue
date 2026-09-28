<template>
  <el-tag :type="meta.type" effect="light" round>{{ meta.text }}</el-tag>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  /** 风险等级：LOW / MEDIUM / HIGH */
  level: {
    type: String,
    default: ''
  }
})

const RISK_MAP = {
  LOW: { type: 'success', text: '低风险' },
  MEDIUM: { type: 'warning', text: '中风险' },
  HIGH: { type: 'danger', text: '高风险' }
}

const meta = computed(() => RISK_MAP[props.level] || { type: 'info', text: '未知' })
</script>
