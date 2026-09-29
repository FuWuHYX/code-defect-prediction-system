<template>
  <div class="sidebar">
    <!-- Logo 区域 -->
    <div class="sidebar-logo" :class="{ collapsed }">
      <div class="logo-mark">CD</div>

      <div v-show="!collapsed" class="logo-text">
        <div class="logo-title">CodeDefect</div>
        <div class="logo-subtitle">缺陷预测平台</div>
      </div>
    </div>

    <!-- 菜单区域 -->
    <el-scrollbar class="sidebar-scroll">
      <el-menu :default-active="activeMenu" :collapse="collapsed" :collapse-transition="false" router
        class="sidebar-menu" background-color="transparent" text-color="#b7c2d4" active-text-color="#ffffff">
        <el-menu-item v-for="item in menus" :key="item.path" :index="item.path">
          <el-icon>
            <component :is="item.icon" />
          </el-icon>

          <template #title>
            {{ item.title }}
          </template>
        </el-menu-item>
      </el-menu>
    </el-scrollbar>

    <!-- 底部品牌区 -->
    <div v-show="!collapsed" class="sidebar-footer">
      <div class="sidebar-footer__name">
        CodeDefect
      </div>

      <div class="sidebar-footer__slogan">
        让代码更可靠
      </div>

      <span class="sidebar-footer__line"></span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { storeToRefs } from 'pinia'

import { useAppStore } from '@/stores/app'
import { useUserStore } from '@/stores/user'

const appStore = useAppStore()
const userStore = useUserStore()
const route = useRoute()

const {
  sidebarCollapsed: collapsed
} = storeToRefs(appStore)

/**
 * 左侧菜单
 */
const allMenus = [
  {
    path: '/dashboard',
    title: '首页',
    icon: 'HomeFilled'
  },
  {
    path: '/projects',
    title: '项目管理',
    icon: 'Folder'
  },
  {
    path: '/commits',
    title: 'Commit分析',
    icon: 'Document'
  },
  {
    path: '/prediction',
    title: '缺陷预测',
    icon: 'DataAnalysis'
  },
  {
    path: '/explanation',
    title: '可解释分析',
    icon: 'MagicStick'
  },
  {
    path: '/models',
    title: '模型管理',
    icon: 'Cpu'
  },
  {
    path: '/users',
    title: '用户管理',
    icon: 'UserFilled',
    roles: ['ADMIN']
  },
  {
    path: '/operation-logs',
    title: '操作日志',
    icon: 'Tickets'
  },
  {
    path: '/profile',
    title: '个人中心',
    icon: 'User'
  }
]

/**
 * 仅「用户管理」为 ADMIN 专属菜单
 * 操作日志对所有登录用户可见（数据范围由后端按角色收口）
 * 其余菜单所有登录用户可见
 */
const menus = computed(() => {
  return allMenus.filter((item) => {
    return (
      !item.roles ||
      item.roles.includes(userStore.userInfo.role)
    )
  })
})

/**
 * 当前激活菜单：el-menu 按路径精确匹配，详情/子路由
 * （/projects/:id、/projects/create、/commits/:id 等）与菜单项
 * /projects、/commits 不相等会导致左侧菜单不高亮。
 * 这里按路由第一段前缀归入所属模块，无法归类时回退原路径。
 */
const activeMenu = computed(() => {
  // 项目下的 Commit 列表（/projects/:projectId/commits）内容即 Commit 分析，归入 Commit 分析模块
  if (route.name === 'ProjectCommitList') {
    return '/commits'
  }

  const firstSegment = '/' + route.path.split('/')[1]
  return allMenus.some((item) => item.path === firstSegment)
    ? firstSegment
    : route.path
})
</script>

<style scoped>
/* =========================================================
   Sidebar 整体
   ========================================================= */

.sidebar {
  position: relative;

  display: flex;
  flex-direction: column;

  width: 100%;
  height: 100%;

  box-sizing: border-box;

  overflow: hidden;

  background:
    radial-gradient(circle at 92% 72%,
      rgba(26, 104, 255, 0.12) 0%,
      rgba(26, 104, 255, 0.05) 18%,
      transparent 42%),
    linear-gradient(180deg,
      #172740 0%,
      #14253f 42%,
      #11223c 72%,
      #10213a 100%);
}


/* =========================================================
   底部科技波纹 - 第一层
   ========================================================= */

.sidebar::before {
  content: '';

  position: absolute;

  left: -10px;
  right: -25px;

  bottom: 72px;

  height: 360px;

  pointer-events: none;

  z-index: 0;

  background-image:
    url("data:image/svg+xml,%3Csvg width='260' height='360' viewBox='0 0 260 360' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='none' stroke='%233b78ec' stroke-opacity='.24' stroke-width='.65'%3E%3Cpath d='M-60 338 C10 334 34 312 61 286 C95 253 111 224 149 209 C193 191 213 146 310 129'/%3E%3Cpath d='M-60 330 C8 326 33 304 60 278 C94 245 111 216 149 201 C193 183 216 139 310 122'/%3E%3Cpath d='M-60 322 C8 318 31 296 59 270 C92 237 109 208 148 193 C192 175 218 131 310 115'/%3E%3Cpath d='M-60 314 C7 310 30 288 57 262 C91 229 108 200 147 185 C191 167 220 123 310 108'/%3E%3Cpath d='M-60 306 C6 302 29 280 56 254 C90 221 107 192 146 177 C190 159 222 115 310 101'/%3E%3Cpath d='M-60 298 C5 294 28 272 55 246 C89 213 106 184 145 169 C189 151 224 107 310 94'/%3E%3Cpath d='M-60 290 C4 286 27 264 54 238 C88 205 105 176 144 161 C188 143 226 99 310 87'/%3E%3Cpath d='M-60 282 C3 278 26 256 53 230 C87 197 104 168 143 153 C187 135 228 91 310 80'/%3E%3Cpath d='M-60 274 C2 270 25 248 52 222 C86 189 103 160 142 145 C186 127 230 83 310 73'/%3E%3Cpath d='M-60 266 C1 262 24 240 51 214 C85 181 102 152 141 137 C185 119 232 75 310 66'/%3E%3Cpath d='M-60 258 C0 254 23 232 50 206 C84 173 101 144 140 129 C184 111 234 67 310 59'/%3E%3Cpath d='M-60 250 C-1 246 22 224 49 198 C83 165 100 136 139 121 C183 103 236 59 310 52'/%3E%3C/g%3E%3C/svg%3E");

  background-repeat: no-repeat;
  background-position: left bottom;
  background-size: 260px 360px;

  opacity: 0.92;

  -webkit-mask-image:
    linear-gradient(to bottom,
      transparent 0%,
      rgba(0, 0, 0, 0.16) 10%,
      rgba(0, 0, 0, 0.68) 34%,
      #000 56%,
      #000 100%);

  mask-image:
    linear-gradient(to bottom,
      transparent 0%,
      rgba(0, 0, 0, 0.16) 10%,
      rgba(0, 0, 0, 0.68) 34%,
      #000 56%,
      #000 100%);
}


/* =========================================================
   底部科技波纹 - 第二层
   ========================================================= */

.sidebar::after {
  content: '';

  position: absolute;

  left: -18px;
  right: -20px;

  bottom: 78px;

  height: 340px;

  pointer-events: none;

  z-index: 0;

  background-image:
    url("data:image/svg+xml,%3Csvg width='270' height='340' viewBox='0 0 270 340' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='none' stroke='%23568cff' stroke-opacity='.20' stroke-width='.75'%3E%3Cpath d='M-70 326 C9 317 42 285 74 253 C108 220 126 199 162 184 C211 164 229 122 325 105'/%3E%3Cpath d='M-70 316 C8 307 41 275 73 243 C107 210 125 189 161 174 C210 154 231 112 325 95'/%3E%3Cpath d='M-70 306 C7 297 40 265 72 233 C106 200 124 179 160 164 C209 144 233 102 325 85'/%3E%3Cpath d='M-70 296 C6 287 39 255 71 223 C105 190 123 169 159 154 C208 134 235 92 325 75'/%3E%3Cpath d='M-70 286 C5 277 38 245 70 213 C104 180 122 159 158 144 C207 124 237 82 325 65'/%3E%3Cpath d='M-70 276 C4 267 37 235 69 203 C103 170 121 149 157 134 C206 114 239 72 325 55'/%3E%3C/g%3E%3C/svg%3E");

  background-repeat: no-repeat;
  background-position: left bottom;
  background-size: 270px 340px;

  opacity: 0.9;

  -webkit-mask-image:
    linear-gradient(to bottom,
      transparent 0%,
      rgba(0, 0, 0, 0.1) 8%,
      rgba(0, 0, 0, 0.58) 32%,
      #000 58%,
      #000 100%);

  mask-image:
    linear-gradient(to bottom,
      transparent 0%,
      rgba(0, 0, 0, 0.1) 8%,
      rgba(0, 0, 0, 0.58) 32%,
      #000 58%,
      #000 100%);
}


/* =========================================================
   Logo
   ========================================================= */

.sidebar-logo {
  position: relative;
  z-index: 2;

  display: flex;
  align-items: center;

  gap: 10px;

  height: 56px;

  padding: 0 16px;

  flex-shrink: 0;

  box-sizing: border-box;

  border-bottom:
    1px solid rgba(255, 255, 255, 0.055);
}


/* 折叠状态 Logo 居中 */
.sidebar-logo.collapsed {
  justify-content: center;

  padding-left: 0;
  padding-right: 0;
}


/* CD Logo */
.logo-mark {
  display: flex;
  align-items: center;
  justify-content: center;

  width: 34px;
  height: 34px;

  flex-shrink: 0;

  border-radius: 8px;

  background:
    linear-gradient(135deg,
      #0875ff 0%,
      #367fff 55%,
      #5597ff 100%);

  box-shadow:
    0 5px 12px rgba(0, 100, 250, 0.2);

  color: #ffffff;

  font-size: 14px;
  font-weight: 700;

  letter-spacing: 0.5px;
}


.logo-text {
  min-width: 0;
}


.logo-title {
  color: #ffffff;

  font-size: 15px;
  font-weight: 700;

  line-height: 1.2;

  white-space: nowrap;
}


.logo-subtitle {
  margin-top: 2px;

  color: #7e8ca3;

  font-size: 11px;

  white-space: nowrap;
}


/* =========================================================
   Scrollbar
   ========================================================= */

.sidebar-scroll {
  position: relative;
  z-index: 2;

  flex: 1;

  min-height: 0;

  width: 100%;
}


.sidebar-scroll :deep(.el-scrollbar__wrap) {
  overflow-x: hidden;
}


.sidebar-scroll :deep(.el-scrollbar__view) {
  width: 100%;
}


/* =========================================================
   Menu 基础
   ========================================================= */

.sidebar-menu {
  width: 100%;

  border-right: none;

  box-sizing: border-box;

  background-color: transparent !important;
}


/* =========================================================
   展开状态
   ========================================================= */

.sidebar-menu:not(.el-menu--collapse) {
  width: 220px;
}


.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item) {

  height: 46px;

  margin: 4px 10px;

  padding-left: 20px;

  border-radius: 8px;

  box-sizing: border-box;

  background-color: transparent !important;

  transition:
    background 0.18s ease,
    color 0.18s ease,
    transform 0.18s ease;
}


/* 展开状态图标 */
.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item .el-icon) {

  width: 20px;
  height: 20px;

  margin-right: 10px;

  font-size: 18px;

  flex-shrink: 0;

  color: #aebbd0;
}


/* 展开 active */
.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item.is-active) {

  background:
    linear-gradient(135deg,
      #1677ff 0%,
      #367ff4 100%) !important;

  box-shadow:
    0 5px 14px rgba(0, 100, 250, 0.18);

  color: #ffffff !important;
}


.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item.is-active .el-icon) {

  color: #ffffff;
}


/* 展开 hover（排除选中项：点击后未移开时保持品牌蓝高亮，不被 hover 底色覆盖） */
.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item:hover:not(.is-active)) {

  background:
    rgba(58, 116, 211, 0.34) !important;

  color: #ffffff !important;
}


.sidebar-menu:not(.el-menu--collapse) :deep(.el-menu-item:hover .el-icon) {

  color: #ffffff;
}


/* =========================================================
   折叠状态
   ========================================================= */

.sidebar-menu.el-menu--collapse {
  width: 100% !important;

  min-width: 0 !important;
}


/* 折叠菜单项 */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item) {

  width: 40px !important;
  height: 40px !important;

  min-width: 40px !important;

  margin-top: 4px !important;
  margin-bottom: 4px !important;

  margin-left: auto !important;
  margin-right: auto !important;

  padding: 0 !important;

  box-sizing: border-box;

  border-radius: 8px;

  display: flex !important;

  align-items: center !important;
  justify-content: center !important;

  line-height: 40px !important;

  text-align: center;

  background-color: transparent !important;

  transition:
    background 0.18s ease,
    color 0.18s ease;
}


/* 折叠菜单图标 */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item .el-icon) {

  width: 20px !important;
  height: 20px !important;

  min-width: 20px !important;

  margin: 0 !important;

  padding: 0 !important;

  display: flex !important;

  align-items: center !important;
  justify-content: center !important;

  flex: 0 0 20px !important;

  font-size: 20px;

  line-height: 20px;

  color: #aebbd0;
}


/* 防止 SVG 基线偏移 */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item .el-icon svg) {

  display: block;

  width: 1em;
  height: 1em;

  margin: 0;
}


/* 折叠时隐藏文字 */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item > span) {

  display: none;
}


/* 折叠 active */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item.is-active) {

  width: 40px !important;
  height: 40px !important;

  background:
    linear-gradient(135deg,
      #1677ff 0%,
      #367ff4 100%) !important;

  box-shadow:
    0 5px 14px rgba(0, 100, 250, 0.2);

  color: #ffffff !important;

  border-radius: 8px;
}


.sidebar-menu.el-menu--collapse :deep(.el-menu-item.is-active .el-icon) {

  color: #ffffff;
}


/* 折叠 hover（排除选中项，同展开态） */
.sidebar-menu.el-menu--collapse :deep(.el-menu-item:hover:not(.is-active)) {

  background:
    rgba(58, 116, 211, 0.34) !important;

  color: #ffffff !important;
}


.sidebar-menu.el-menu--collapse :deep(.el-menu-item:hover .el-icon) {

  color: #ffffff;
}


/* tooltip wrapper 居中 */
.sidebar-menu.el-menu--collapse :deep(.el-tooltip__trigger) {

  display: flex;

  align-items: center;
  justify-content: center;
}


/* =========================================================
   底部品牌区
   ========================================================= */

.sidebar-footer {
  position: relative;
  z-index: 3;

  flex-shrink: 0;

  padding:
    18px 26px 25px;

  border-top: none;
}


/* 品牌区分界线：两端渐隐的细蓝线 */
.sidebar-footer::after {
  content: '';

  position: absolute;

  top: 0;
  left: 22px;
  right: 22px;

  height: 1px;

  pointer-events: none;

  background:
    linear-gradient(90deg,
      rgba(120, 160, 225, 0) 0%,
      rgba(130, 172, 238, 0.42) 18%,
      rgba(150, 190, 248, 0.55) 50%,
      rgba(130, 172, 238, 0.42) 82%,
      rgba(120, 160, 225, 0) 100%);
}


/* Footer 底部渐暗 */
.sidebar-footer::before {
  content: '';

  position: absolute;

  left: 0;
  right: 0;

  bottom: 0;

  height: 115px;

  z-index: -1;

  pointer-events: none;

  background:
    linear-gradient(to bottom,
      rgba(16, 33, 58, 0) 0%,
      rgba(16, 33, 58, 0.28) 32%,
      rgba(16, 33, 58, 0.72) 100%);
}


.sidebar-footer__name {
  font-size: 14px;
  font-weight: 500;

  color:
    rgba(236, 243, 255, 0.93);

  letter-spacing: 0.1px;
}


.sidebar-footer__slogan {
  margin-top: 8px;

  font-size: 11.5px;

  color:
    rgba(145, 165, 199, 0.66);

  letter-spacing: 2px;
}


/* 底部横线 */
.sidebar-footer__line {
  position: relative;

  display: block;

  width: 88px;
  height: 3px;

  margin-top: 15px;

  border-radius: 10px;

  background:
    rgba(73, 113, 176, 0.26);
}


/* 横线前段亮色 */
.sidebar-footer__line::before {
  content: '';

  position: absolute;

  left: 0;
  top: 0;

  width: 35px;
  height: 3px;

  border-radius: 10px;

  background:
    linear-gradient(90deg,
      #f3f7ff 0%,
      #afccff 100%);

  box-shadow:
    0 0 6px rgba(100, 160, 255, 0.18);
}


/* =========================================================
   通用细节
   ========================================================= */

.sidebar-menu :deep(.el-menu-item:focus) {
  outline: none;
}


/* Element Plus 菜单背景透明 */
.sidebar-menu :deep(.el-menu-item) {
  --el-menu-bg-color: transparent;
}


/* =========================================================
   较矮屏幕适配
   ========================================================= */

@media (max-height: 760px) {

  .sidebar::before {
    bottom: 54px;

    height: 300px;

    background-size: 220px 310px;
  }


  .sidebar::after {
    bottom: 58px;

    height: 285px;

    background-size: 225px 290px;
  }


  .sidebar-footer {
    padding-bottom: 16px;
  }
}
</style>