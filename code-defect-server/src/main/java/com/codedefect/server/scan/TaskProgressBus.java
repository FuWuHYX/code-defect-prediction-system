package com.codedefect.server.scan;

import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Consumer;

/**
 * 任务进度事件总线（进程内，SSE 订阅的唯一分发点）。
 *
 * <p>设计：</p>
 * <ul>
 *   <li>扫描编排层每次落库任务进度后调用 {@link #publish}，总线缓存最新快照并分发给该任务的订阅者；</li>
 *   <li>订阅者（SSE 连接）通过 {@link #subscribe} 注册，注册后立即收到缓存的最新快照
 *       （晚加入也能立刻看到当前进度），返回退订函数；</li>
 *   <li>终态快照分发后即清理缓存与订阅列表，避免长期运行后内存膨胀
 *       （终态之后的新连接改为查数据库获取快照）；</li>
 *   <li>单个订阅者消费异常只移除该订阅者，不影响其他连接与扫描主流程。</li>
 * </ul>
 */
@Slf4j
@Component
public class TaskProgressBus {

    /** taskId → 最新进度快照（终态分发后清除） */
    private final ConcurrentHashMap<Long, TaskSnapshot> latest = new ConcurrentHashMap<>();

    /** taskId → 订阅者列表 */
    private final ConcurrentHashMap<Long, CopyOnWriteArrayList<Consumer<TaskSnapshot>>> listeners =
            new ConcurrentHashMap<>();

    /**
     * 发布进度：缓存 → 分发 → 终态清理。
     */
    public void publish(TaskSnapshot snapshot) {
        if (snapshot == null || snapshot.taskId() == null) {
            return;
        }
        Long taskId = snapshot.taskId();
        if (!snapshot.terminal()) {
            latest.put(taskId, snapshot);
        }
        List<Consumer<TaskSnapshot>> consumers = listeners.get(taskId);
        if (consumers != null) {
            for (Consumer<TaskSnapshot> consumer : consumers) {
                try {
                    consumer.accept(snapshot);
                } catch (Exception e) {
                    log.debug("任务进度订阅者消费失败，移除订阅 taskId={} reason={}", taskId, e.getMessage());
                    consumers.remove(consumer);
                }
            }
        }
        if (snapshot.terminal()) {
            latest.remove(taskId);
            // 终态已分发，清除订阅列表（退订由连接关闭时的 cleanup 兜底）
            listeners.remove(taskId);
        }
    }

    /**
     * 订阅任务进度。
     *
     * @return 退订 Runnable（SSE 连接关闭 / 超时时调用）
     */
    public Runnable subscribe(Long taskId, Consumer<TaskSnapshot> consumer) {
        CopyOnWriteArrayList<Consumer<TaskSnapshot>> list =
                listeners.computeIfAbsent(taskId, key -> new CopyOnWriteArrayList<>());
        list.add(consumer);

        // 注册后立即补发缓存快照（若恰好在终态清理后订阅，缓存缺失，由 Controller 查库补快照）
        TaskSnapshot cached = latest.get(taskId);
        if (cached != null) {
            try {
                consumer.accept(cached);
            } catch (Exception e) {
                list.remove(consumer);
            }
        }
        return () -> {
            CopyOnWriteArrayList<Consumer<TaskSnapshot>> current = listeners.get(taskId);
            if (current != null) {
                current.remove(consumer);
            }
        };
    }
}
