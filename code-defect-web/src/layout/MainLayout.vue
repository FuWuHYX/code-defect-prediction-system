<template>
  <el-container class="layout-wrapper">
    <el-aside :width="sidebarWidth" class="layout-aside">
      <Sidebar />
    </el-aside>
    <el-container class="layout-body">
      <el-header class="layout-header" height="56px">
        <Header />
      </el-header>
      <el-main class="layout-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useAppStore } from '@/stores/app'
import Sidebar from './Sidebar.vue'
import Header from './Header.vue'

const appStore = useAppStore()
const { sidebarCollapsed } = storeToRefs(appStore)

const sidebarWidth = computed(() => (sidebarCollapsed.value ? '64px' : '220px'))
</script>

<style scoped>
.layout-wrapper {
  height: 100%;
}

.layout-aside {
  background: var(--cd-sidebar);
  transition: width 0.2s ease;
  overflow: hidden;
}

.layout-body {
  min-width: 0;
}

.layout-header {
  display: flex;
  align-items: center;
  padding: 0;
  background: #ffffff;
  border-bottom: 1px solid var(--cd-border);
  box-shadow: 0 1px 4px rgba(31, 45, 61, 0.04);
}

.layout-main {
  padding: 18px 20px;
  background: var(--cd-bg);
  overflow-y: auto;
}
</style>
