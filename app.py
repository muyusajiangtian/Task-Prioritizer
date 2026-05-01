import streamlit as st
import pandas as pd
import re
from datetime import datetime, date
from io import StringIO
from database import TaskDatabase
from ai_service import AIPrioritizer
import os
import uuid

try:
    from streamlit_sortables import sort_items
    HAS_SORTABLES = True
except ImportError:
    HAS_SORTABLES = False
except Exception as e:
    st.warning(f"streamlit-sortables 加载错误: {str(e)}")
    HAS_SORTABLES = False

st.set_page_config(
    page_title="任务优先级看板",
    page_icon="📋",
    layout="wide",
    initial_sidebar_state="expanded"
)

PRIORITY_COLORS = {
    'highest': '#FF4B4B',
    'high': '#FF9F43',
    'medium': '#FFD93D',
    'low': '#6BCB77',
    'lowest': '#4D96FF'
}

PRIORITY_LABELS = {
    'highest': '最高',
    'high': '高',
    'medium': '中',
    'low': '低',
    'lowest': '最低'
}

PRIORITY_ORDER = ['highest', 'high', 'medium', 'low', 'lowest']


@st.cache_resource
def get_database():
    return TaskDatabase()


def get_prioritizer():
    use_ollama = st.session_state.get('use_ollama', True)
    model_name = st.session_state.get('model_name', 'llama3')
    return AIPrioritizer(use_ollama=use_ollama, model_name=model_name)


def generate_unique_key():
    return str(uuid.uuid4())[:8]


def init_session_state():
    if 'show_add_form' not in st.session_state:
        st.session_state.show_add_form = False
    if 'editing_task' not in st.session_state:
        st.session_state.editing_task = None
    if 'ai_processing' not in st.session_state:
        st.session_state.ai_processing = False
    if 'use_ollama' not in st.session_state:
        st.session_state.use_ollama = True
    if 'model_name' not in st.session_state:
        st.session_state.model_name = 'llama3'
    if 'view_mode' not in st.session_state:
        st.session_state.view_mode = '列表'


def force_refresh():
    st.rerun()


def render_sidebar():
    with st.sidebar:
        st.title("⚙️ 设置")
        
        st.subheader("AI 模型配置")
        use_ollama = st.toggle("使用本地 Ollama", value=st.session_state.use_ollama)
        st.session_state.use_ollama = use_ollama
        
        if use_ollama:
            model_name = st.text_input(
                "Ollama 模型名称", 
                value=st.session_state.model_name,
                placeholder="例如: llama3, mistral, codellama"
            )
            st.session_state.model_name = model_name
            st.info("请确保已安装 Ollama 并启动服务")
        else:
            model_name = st.text_input(
                "OpenAI 模型名称", 
                value=st.session_state.model_name if st.session_state.model_name != 'llama3' else 'gpt-3.5-turbo',
                placeholder="例如: gpt-3.5-turbo, gpt-4"
            )
            st.session_state.model_name = model_name
            
            api_key = st.text_input(
                "OpenAI API Key",
                type="password",
                value=os.getenv("OPENAI_API_KEY", ""),
                placeholder="sk-..."
            )
            if api_key:
                os.environ["OPENAI_API_KEY"] = api_key
        
        st.divider()
        
        st.subheader("快捷操作")
        if st.button("📊 导出为 CSV", use_container_width=True):
            export_to_csv()
        
        if st.button("🗑️ 清除所有任务", use_container_width=True, type="secondary"):
            if st.session_state.get('confirm_clear', False):
                db = get_database()
                tasks = db.get_all_tasks()
                for task in tasks:
                    db.delete_task(task['id'])
                st.session_state.confirm_clear = False
                st.success("✅ 所有任务已清除")
                st.rerun()
            else:
                st.session_state.confirm_clear = True
                st.warning("⚠️ 再次点击确认清除所有任务")
        
        st.divider()
        
        st.markdown("### 使用说明")
        st.markdown("""
1. **添加任务**: 点击"添加新任务"按钮
2. **设置依赖**: 在任务卡片中选择依赖的任务
3. **AI 排序**: 点击"AI 重排优先级"按钮
4. **手动调整**: 在列表视图中使用拖拽排序
5. **导出**: 点击侧边栏的导出按钮
        """)


def render_add_task_form():
    if not st.session_state.show_add_form:
        if st.button("➕ 添加新任务", type="primary", use_container_width=True):
            st.session_state.show_add_form = True
            st.rerun()
        return
    
    st.subheader("📝 添加新任务")
    
    with st.form("add_task_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        
        with col1:
            title = st.text_input("任务标题 *", placeholder="输入任务标题")
            deadline = st.date_input(
                "截止日期",
                min_value=date.today()
            )
        
        with col2:
            estimated_hours = st.number_input(
                "预估工时 (小时)",
                min_value=0.0,
                max_value=1000.0,
                value=1.0,
                step=0.5
            )
        
        description = st.text_area(
            "任务描述",
            placeholder="详细描述任务内容...",
            height=100
        )
        
        col_submit, col_cancel = st.columns(2)
        with col_submit:
            submitted = st.form_submit_button("✅ 添加任务", type="primary")
        with col_cancel:
            cancel = st.form_submit_button("❌ 取消")
        
        if submitted:
            if not title.strip():
                st.error("任务标题不能为空")
            else:
                db = get_database()
                task_id = db.add_task(
                    title=title.strip(),
                    description=description.strip() if description else "",
                    deadline=deadline.strftime("%Y-%m-%d"),
                    estimated_hours=estimated_hours
                )
                st.success(f"任务 '{title}' 添加成功！")
                st.session_state.show_add_form = False
                force_refresh()
        
        if cancel:
            st.session_state.show_add_form = False
            st.rerun()


def render_task_card(task: dict, db: TaskDatabase, show_buttons: bool = True):
    priority_color = PRIORITY_COLORS.get(task['priority'], '#808080')
    priority_label = PRIORITY_LABELS.get(task['priority'], '中')
    
    with st.container():
        st.markdown(f"""
        <div style="
            border-left: 4px solid {priority_color};
            padding: 12px 16px;
            margin: 10px 0;
            background-color: #f8f9fa;
            border-radius: 0 8px 8px 0;
            box-shadow: 0 2px 4px rgba(0,0,0,0.05);
        ">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <h4 style="margin: 0; font-size: 16px;">{task['title']}</h4>
                <span style="
                    background-color: {priority_color};
                    color: white;
                    padding: 4px 12px;
                    border-radius: 20px;
                    font-size: 12px;
                    font-weight: bold;
                    white-space: nowrap;
                ">
                    {priority_label}
                </span>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        col1, col2, col3 = st.columns([3, 2, 1])
        
        with col1:
            if task.get('description'):
                st.markdown(f"**📝 描述:** {task['description']}")
            
            dependencies = db.get_task_dependencies(task['id'])
            if dependencies:
                dep_titles = []
                for dep_id in dependencies:
                    dep_task = db.get_task(dep_id)
                    if dep_task:
                        dep_titles.append(f"「{dep_task['title']}」")
                dep_display = ", ".join(dep_titles)
                st.markdown(f"**🔗 依赖:** {dep_display}")
            else:
                st.markdown("**🔗 依赖:** 无")
        
        with col2:
            if task.get('deadline'):
                st.markdown(f"**📅 截止日期:** {task['deadline']}")
            else:
                st.markdown("**📅 截止日期:** 未设置")
            
            if task.get('estimated_hours'):
                st.markdown(f"**⏱️ 预估工时:** {task['estimated_hours']} 小时")
            else:
                st.markdown("**⏱️ 预估工时:** 未设置")
            
            if task.get('priority_reason'):
                with st.expander("💡 优先级理由", expanded=False):
                    st.markdown(task['priority_reason'])
        
        with col3:
            if show_buttons:
                st.markdown("<div style='text-align: center;'>", unsafe_allow_html=True)
                if st.button("🗑️ 删除", key=f"del_{task['id']}", help="删除此任务", use_container_width=True):
                    db.delete_task(task['id'])
                    st.success(f"✅ 任务 '{task['title']}' 已删除")
                    st.rerun()
                st.markdown("</div>", unsafe_allow_html=True)


def render_dependency_selector(task: dict, db: TaskDatabase):
    task_id = task['id']
    
    with st.expander("🔗 管理依赖关系", expanded=False):
        all_tasks = db.get_all_tasks()
        other_tasks = [t for t in all_tasks if t['id'] != task_id]
        
        col1, col2 = st.columns(2)
        
        current_dependencies = db.get_task_dependencies(task_id)
        available_tasks = [t for t in other_tasks if t['id'] not in current_dependencies]
        
        with col1:
            st.markdown("**➕ 添加依赖:**")
            
            if not other_tasks:
                st.warning("⚠️ 暂无其他任务可添加为依赖")
            elif not available_tasks:
                st.info("ℹ️ 所有其他任务已添加为依赖")
            else:
                task_options = {t['id']: t['title'] for t in available_tasks}
                
                add_key = f"add_dep_{task_id}"
                
                selected = st.multiselect(
                    f"选择 '{task['title']}' 依赖的任务",
                    options=list(task_options.keys()),
                    format_func=lambda x: task_options[x],
                    key=add_key,
                    placeholder="点击选择任务..."
                )
                
                if selected:
                    for dep_id in selected:
                        if db.add_dependency(task_id, dep_id):
                            st.success(f"✅ 已添加依赖: {task_options[dep_id]}")
                        else:
                            st.error(f"❌ 无法添加依赖（可能造成循环依赖）")
                    st.rerun()
        
        with col2:
            st.markdown("**➖ 移除依赖:**")
            
            if not current_dependencies:
                st.info("ℹ️ 暂无已添加的依赖")
            else:
                current_dep_tasks = {}
                for dep_id in current_dependencies:
                    dep_task = db.get_task(dep_id)
                    if dep_task:
                        current_dep_tasks[dep_id] = dep_task['title']
                
                remove_key = f"remove_dep_{task_id}"
                
                to_remove = st.multiselect(
                    f"选择要移除的依赖",
                    options=list(current_dep_tasks.keys()),
                    format_func=lambda x: current_dep_tasks[x],
                    key=remove_key,
                    placeholder="点击选择任务..."
                )
                
                if to_remove:
                    for dep_id in to_remove:
                        db.remove_dependency(task_id, dep_id)
                        st.success(f"✅ 已移除依赖: {current_dep_tasks[dep_id]}")
                    st.rerun()


def render_draggable_list(tasks: list, db: TaskDatabase):
    st.subheader("📝 任务列表（可拖拽排序）")
    
    if not tasks:
        st.info("暂无任务，请添加新任务")
        return
    
    if HAS_SORTABLES:
        task_id_to_task = {task['id']: task for task in tasks}
        original_order = [task['id'] for task in tasks]
        
        sortable_items = []
        for task in tasks:
            priority_label = PRIORITY_LABELS.get(task['priority'], '中')
            priority_color = PRIORITY_COLORS.get(task['priority'], '#808080')
            
            desc_preview = ""
            if task.get('description'):
                desc = task['description'][:50]
                if len(task['description']) > 50:
                    desc += "..."
                desc_preview = f"\n   💬 {desc}"
            
            deadline_text = f" | 📅 {task['deadline']}" if task.get('deadline') else ""
            
            item_display = f"📋 [ID:{task['id']}] {task['title']} [{priority_label}]{deadline_text}{desc_preview}"
            sortable_items.append(item_display)
        
        st.markdown("**拖拽下方任务调整顺序（顶部优先级最高）：**")
        st.caption("💡 提示：拖拽任务调整顺序后，新顺序会自动保存到数据库")
        
        try:
            custom_style = """
            .sortable-component {
                background-color: #f8f9fa;
                border-radius: 12px;
                padding: 16px;
                margin: 16px 0;
                border: 1px solid #e0e0e0;
                box-shadow: 0 2px 8px rgba(0,0,0,0.06);
            }
            .sortable-item {
                background-color: white;
                border: 2px solid #e0e0e0;
                border-radius: 10px;
                padding: 16px 20px;
                margin: 10px 0;
                cursor: grab;
                transition: all 0.25s ease;
                font-size: 14px;
                line-height: 1.5;
                white-space: pre-wrap;
            }
            .sortable-item:hover {
                background-color: #f0f8ff;
                border-color: #4a9eff;
                box-shadow: 0 4px 16px rgba(74, 158, 255, 0.2);
                transform: translateY(-2px);
            }
            """
            
            sorted_items = sort_items(
                sortable_items,
                key="sortable_tasks_main",
                custom_style=custom_style
            )
            
            if sorted_items and len(sorted_items) == len(tasks):
                new_order = []
                for sorted_item in sorted_items:
                    match = re.search(r'\[ID:(\d+)\]', sorted_item)
                    if match:
                        task_id = int(match.group(1))
                        if task_id in task_id_to_task and task_id not in new_order:
                            new_order.append(task_id)
                
                if new_order != original_order and len(new_order) == len(original_order):
                    db.reorder_priorities(new_order)
                    st.success("✅ 排序已保存到数据库！")
                    
        except Exception as e:
            st.error(f"拖拽排序组件错误: {str(e)}")
            st.info("🔄 正在使用备用排序模式...")
            render_simple_task_list(tasks, db)
    else:
        st.warning("⚠️ 未安装 streamlit-sortables，使用简单列表模式")
        st.info("💡 请运行: pip install streamlit-sortables")
        render_simple_task_list(tasks, db)
    
    st.divider()
    st.markdown("### 任务详情与依赖管理")
    
    current_tasks = db.get_all_tasks()
    for task in current_tasks:
        render_task_card(task, db, show_buttons=True)
        render_dependency_selector(task, db)
        st.divider()


def render_simple_task_list(tasks: list, db: TaskDatabase):
    st.markdown("**📋 任务列表（点击 ⬆️/⬇️ 调整顺序）：**")
    
    for i, task in enumerate(tasks):
        col1, col2, col3, col4 = st.columns([5, 1, 1, 1])
        
        priority_color = PRIORITY_COLORS.get(task['priority'], '#808080')
        priority_label = PRIORITY_LABELS.get(task['priority'], '中')
        
        with col1:
            st.markdown(f"""
            <div style="
                border-left: 3px solid {priority_color};
                padding: 8px 12px;
                margin: 5px 0;
                background-color: #f8f9fa;
                border-radius: 0 5px 5px 0;
            ">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;">
                    <span><strong>{task['title']}</strong></span>
                    <span style="
                        background-color: {priority_color};
                        color: white;
                        padding: 2px 8px;
                        border-radius: 12px;
                        font-size: 11px;
                        white-space: nowrap;
                    ">
                        {priority_label}
                    </span>
                </div>
            </div>
            """, unsafe_allow_html=True)
        
        with col2:
            if i > 0:
                if st.button("⬆️", key=f"up_{task['id']}", help="上移"):
                    current_tasks = db.get_all_tasks()
                    new_order = []
                    for idx, t in enumerate(current_tasks):
                        if idx == i - 1:
                            new_order.append(task['id'])
                        elif idx == i:
                            new_order.append(current_tasks[i-1]['id'])
                        else:
                            new_order.append(t['id'])
                    db.reorder_priorities(new_order)
                    st.success("✅ 顺序已更新")
                    st.rerun()
        
        with col3:
            if i < len(tasks) - 1:
                if st.button("⬇️", key=f"down_{task['id']}", help="下移"):
                    current_tasks = db.get_all_tasks()
                    new_order = []
                    for idx, t in enumerate(current_tasks):
                        if idx == i:
                            new_order.append(current_tasks[i+1]['id'])
                        elif idx == i + 1:
                            new_order.append(task['id'])
                        else:
                            new_order.append(t['id'])
                    db.reorder_priorities(new_order)
                    st.success("✅ 顺序已更新")
                    st.rerun()
        
        with col4:
            if st.button("🗑️", key=f"del_simple_{task['id']}", help="删除任务"):
                db.delete_task(task['id'])
                st.success(f"✅ 任务 '{task['title']}' 已删除")
                st.rerun()


def render_kanban_view(tasks: list, db: TaskDatabase):
    st.subheader("📊 任务看板")
    
    col_highest, col_high, col_medium, col_low, col_lowest = st.columns(5)
    
    columns = {
        'highest': col_highest,
        'high': col_high,
        'medium': col_medium,
        'low': col_low,
        'lowest': col_lowest
    }
    
    for priority, col in columns.items():
        with col:
            priority_label = PRIORITY_LABELS[priority]
            priority_color = PRIORITY_COLORS[priority]
            priority_tasks = [t for t in tasks if t['priority'] == priority]
            
            st.markdown(f"""
            <div style="
                background-color: {priority_color};
                color: white;
                padding: 12px;
                border-radius: 8px 8px 0 0;
                text-align: center;
                font-weight: bold;
                font-size: 14px;
            ">
                {priority_label} ({len(priority_tasks)})
            </div>
            """, unsafe_allow_html=True)
            
            with st.container():
                if not priority_tasks:
                    st.markdown("""
                    <div style="
                        background-color: #f8f9fa;
                        padding: 20px;
                        text-align: center;
                        color: #999;
                        border-radius: 0 0 8px 8px;
                        min-height: 80px;
                    ">
                        📭 暂无任务
                    </div>
                    """, unsafe_allow_html=True)
                else:
                    for task in priority_tasks:
                        with st.expander(f"📋 {task['title']}", expanded=False):
                            if task.get('description'):
                                st.markdown(f"**📝 描述:** {task['description']}")
                            if task.get('deadline'):
                                st.markdown(f"**📅 截止日期:** {task['deadline']}")
                            if task.get('estimated_hours'):
                                st.markdown(f"**⏱️ 预估工时:** {task['estimated_hours']} 小时")
                            
                            dependencies = db.get_task_dependencies(task['id'])
                            if dependencies:
                                dep_titles = []
                                for dep_id in dependencies:
                                    dep_task = db.get_task(dep_id)
                                    if dep_task:
                                        dep_titles.append(f"「{dep_task['title']}」")
                                st.markdown(f"**🔗 依赖:** {', '.join(dep_titles)}")
                            else:
                                st.markdown("**🔗 依赖:** 无")
                            
                            if task.get('priority_reason'):
                                st.markdown(f"**💡 理由:** {task['priority_reason']}")
                            
                            col_del, _ = st.columns([1, 2])
                            with col_del:
                                if st.button("🗑️ 删除", key=f"kanban_del_{task['id']}"):
                                    db.delete_task(task['id'])
                                    st.success(f"✅ 任务 '{task['title']}' 已删除")
                                    st.rerun()


def render_task_list(tasks: list, db: TaskDatabase):
    render_draggable_list(tasks, db)


def ai_reprioritize():
    db = get_database()
    tasks = db.get_all_tasks()
    
    if not tasks:
        st.warning("没有任务可排序")
        return
    
    try:
        prioritizer = get_prioritizer()
        prioritized_tasks = prioritizer.prioritize_tasks(tasks, db)
        
        for task in prioritized_tasks:
            db.update_task(
                task['id'],
                priority=task['priority'],
                priority_reason=task.get('priority_reason', '')
            )
        
        task_ids_ordered = [t['id'] for t in prioritized_tasks]
        db.reorder_priorities(task_ids_ordered)
        
        st.success("AI 优先级排序完成！任务已按优先级重新排列。")
        force_refresh()
        
    except Exception as e:
        st.error(f"AI 排序失败: {str(e)}")
        st.info("请检查 AI 模型配置是否正确")


def export_to_csv():
    db = get_database()
    tasks = db.get_all_tasks()
    
    if not tasks:
        st.warning("没有任务可导出")
        return
    
    data = []
    for task in tasks:
        dependencies = db.get_task_dependencies(task['id'])
        dep_titles = []
        for dep_id in dependencies:
            dep_task = db.get_task(dep_id)
            if dep_task:
                dep_titles.append(dep_task['title'])
        
        data.append({
            '任务ID': task['id'],
            '标题': task['title'],
            '描述': task.get('description', ''),
            '截止日期': task.get('deadline', ''),
            '预估工时(小时)': task.get('estimated_hours', 0),
            '优先级': PRIORITY_LABELS.get(task.get('priority', 'medium'), '中'),
            '优先级理由': task.get('priority_reason', ''),
            '依赖任务': ', '.join(dep_titles) if dep_titles else '无',
            '创建时间': task.get('created_at', '')
        })
    
    df = pd.DataFrame(data)
    
    csv = df.to_csv(index=False, encoding='utf-8-sig')
    
    st.download_button(
        label="📥 下载 CSV 文件",
        data=csv,
        file_name=f"任务列表_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime='text/csv'
    )


def main():
    init_session_state()
    db = get_database()
    
    st.title("📋 任务优先级看板")
    st.markdown("---")
    
    render_sidebar()
    
    render_add_task_form()
    
    st.markdown("---")
    
    col_ai, col_view = st.columns([1, 1])
    
    with col_ai:
        if st.button("🤖 AI 重排优先级", type="primary", use_container_width=True):
            with st.spinner("AI 正在分析任务..."):
                ai_reprioritize()
    
    with col_view:
        current_view = st.session_state.get('view_mode', '列表')
        view_mode = st.radio(
            "视图模式",
            options=["列表", "看板"],
            horizontal=True,
            label_visibility="collapsed",
            index=0 if current_view == "列表" else 1,
            key="view_radio"
        )
        if view_mode != current_view:
            st.session_state.view_mode = view_mode
            st.rerun()
    
    tasks = db.get_all_tasks()
    
    if st.session_state.view_mode == "列表":
        render_task_list(tasks, db)
    else:
        render_kanban_view(tasks, db)


if __name__ == "__main__":
    main()
