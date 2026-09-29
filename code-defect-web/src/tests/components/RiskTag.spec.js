import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RiskTag from '@/components/RiskTag.vue'

// el-tag 用轻量桩替代，避免引入完整 ElementPlus 运行时，只验证等级映射文案
const tagStub = {
  template: '<span class="el-tag-stub"><slot /></span>'
}

function mountTag(level) {
  return mount(RiskTag, {
    props: { level },
    global: { stubs: { 'el-tag': tagStub } }
  })
}

describe('RiskTag 风险标签', () => {
  it('LOW 渲染低风险', () => {
    expect(mountTag('LOW').text()).toContain('低风险')
  })

  it('MEDIUM 渲染中风险', () => {
    expect(mountTag('MEDIUM').text()).toContain('中风险')
  })

  it('HIGH 渲染高风险', () => {
    expect(mountTag('HIGH').text()).toContain('高风险')
  })

  it('未知 / 空等级降级为未知', () => {
    expect(mountTag('').text()).toContain('未知')
    expect(mountTag('WHATEVER').text()).toContain('未知')
  })
})
