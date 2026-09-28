<template>
  <div class="metric-card" :style="{ '--metric-color': color }">
    <div class="metric-icon">
      <el-icon :size="20"><component :is="icon" /></el-icon>
    </div>
    <div class="metric-body">
      <div class="metric-value">
        <template v-if="numeric !== null && numeric !== undefined && numeric !== ''">
          {{ countDisplay }}<span v-if="suffix" class="metric-suffix">{{ suffix }}</span>
        </template>
        <template v-else>
          {{ value }}<span v-if="suffix" class="metric-suffix">{{ suffix }}</span>
        </template>
      </div>
      <div class="metric-title">{{ title }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useCountUp } from '@/composables/useCountUp'

const props = defineProps({
  title: {
    type: String,
    required: true
  },
  /** 非动画场景的最终展示值（numeric 缺省时使用） */
  value: {
    type: [String, Number],
    default: '--'
  },
  /** 需要 CountUp 动画时传入真实数字（null/undefined 表示不可用，回退到 value） */
  numeric: {
    type: Number,
    default: null
  },
  decimals: {
    type: Number,
    default: 0
  },
  suffix: {
    type: String,
    default: ''
  },
  /** Element Plus 图标组件名（全局注册） */
  icon: {
    type: String,
    default: 'DataAnalysis'
  },
  color: {
    type: String,
    default: '#0064FA'
  }
})

const numericSource = computed(() => props.numeric)
const { display: countDisplay } = useCountUp(numericSource, {
  decimals: props.decimals,
  fallback: '--'
})
</script>

<style scoped>
.metric-card {
  display: flex;
  align-items: center;
  gap: 12px;
  height: 100%;
  background: #ffffff;
  border: 1px solid #f2f3f5;
  border-radius: 8px;
  padding: 16px 18px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.05);
  transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
}

.metric-card:hover {
  transform: translateY(-2px);
  border-color: #e0e6f0;
  box-shadow: 0 8px 18px rgba(0, 0, 0, 0.08);
}

.metric-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 8px;
  color: var(--metric-color);
  background: color-mix(in srgb, var(--metric-color) 10%, #ffffff);
  flex-shrink: 0;
}

.metric-body {
  min-width: 0;
}

.metric-value {
  font-size: 22px;
  font-weight: 700;
  color: #1d2129;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.metric-suffix {
  margin-left: 3px;
  font-size: 12px;
  font-weight: 400;
  color: #86909c;
}

.metric-title {
  margin-top: 3px;
  font-size: 12.5px;
  color: #4e5969;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
