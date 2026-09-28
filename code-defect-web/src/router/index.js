import { createRouter, createWebHistory } from "vue-router";
import { ElMessage } from "element-plus";
import { useUserStore } from "@/stores/user";

import MainLayout from "@/layout/MainLayout.vue";
import LoginView from "@/views/auth/LoginView.vue";
import DashboardView from "@/views/dashboard/DashboardView.vue";
import ProjectListView from "@/views/project/ProjectListView.vue";
import ProjectCreateView from "@/views/project/ProjectCreateView.vue";
import ProjectDetailView from "@/views/project/ProjectDetailView.vue";
import CommitListView from "@/views/commit/CommitListView.vue";
import CommitDetailView from "@/views/commit/CommitDetailView.vue";
import PredictionView from "@/views/prediction/PredictionView.vue";
import ExplanationView from "@/views/explanation/ExplanationView.vue";
import ModelManagementView from "@/views/model/ModelManagementView.vue";
import UserManagementView from "@/views/user/UserManagementView.vue";
import ProfileView from "@/views/user/ProfileView.vue";

const routes = [
  {
    path: "/login",
    name: "Login",
    component: LoginView,
    meta: { title: "登录", public: true },
  },
  {
    path: "/",
    component: MainLayout,
    redirect: "/dashboard",
    children: [
      {
        path: "dashboard",
        name: "Dashboard",
        component: DashboardView,
        meta: { title: "首页" },
      },
      {
        path: "projects",
        name: "ProjectList",
        component: ProjectListView,
        meta: { title: "项目管理" },
      },
      {
        path: "projects/create",
        name: "ProjectCreate",
        component: ProjectCreateView,
        meta: { title: "新增项目" },
      },
      {
        path: "projects/:id/edit",
        name: "ProjectEdit",
        component: ProjectCreateView,
        meta: { title: "编辑项目" },
      },
      {
        path: "projects/:projectId/commits",
        name: "ProjectCommitList",
        component: CommitListView,
        meta: { title: "Commit列表" },
      },
      {
        path: "projects/:id",
        name: "ProjectDetail",
        component: ProjectDetailView,
        meta: { title: "项目详情" },
      },
      {
        path: "commits",
        name: "CommitList",
        component: CommitListView,
        meta: { title: "Commit分析" },
      },
      {
        path: "commits/:id",
        name: "CommitDetail",
        component: CommitDetailView,
        meta: { title: "Commit详情" },
      },
      {
        // commitId 可选，便于侧边菜单直接进入 /prediction
        path: "prediction/:commitId?",
        name: "Prediction",
        component: PredictionView,
        meta: { title: "缺陷预测" },
      },
      {
        path: "explanation/:commitId?",
        name: "Explanation",
        component: ExplanationView,
        meta: { title: "可解释分析" },
      },
      {
        path: "models",
        name: "ModelManagement",
        component: ModelManagementView,
        meta: { title: "模型管理" },
      },
      {
        path: "users",
        name: "UserManagement",
        component: UserManagementView,
        meta: { title: "用户管理", roles: ["ADMIN"] },
      },
      {
        path: "profile",
        name: "Profile",
        component: ProfileView,
        meta: { title: "个人中心" },
      },
    ],
  },
  {
    path: "/:pathMatch(.*)*",
    redirect: "/dashboard",
  },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
});

/**
 * 全局路由守卫：
 * 1) 未登录访问后台页面 → /login（携带 redirect 回跳）
 * 2) 已登录访问 /login → /dashboard
 * 3) 角色受限页面（meta.roles，如用户管理仅 ADMIN）→ 跳回 /dashboard 并提示无权限
 */
router.beforeEach(async (to) => {
  const userStore = useUserStore();

  if (to.meta.public) {
    // 已登录访问登录页 → 直接进入系统
    if (userStore.isLoggedIn) {
      return { path: "/dashboard" };
    }
    return true;
  }

  // 未登录：先跳登录页
  if (!userStore.isLoggedIn) {
    return { path: "/login", query: { redirect: to.fullPath } };
  }

  // 恢复刷新后的用户信息（用户管理菜单的角色依赖）
  if (!userStore.userInfo.id) {
    await userStore.loadCurrentUser();
  }

  // 角色校验：meta.roles 存在且当前角色不在其中
  const roles = to.meta.roles;
  if (roles && roles.length && !roles.includes(userStore.userInfo.role)) {
    ElMessage.warning("无权限访问该页面");
    return { path: "/dashboard" };
  }
  return true;
});

router.afterEach((to) => {
  document.title = to.meta.title
    ? `${to.meta.title} - 代码缺陷预测与可解释分析系统`
    : "代码缺陷预测与可解释分析系统";
});

export default router;
