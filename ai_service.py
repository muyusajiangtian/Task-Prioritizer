import os
from typing import List, Dict, Any, Optional
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from langchain_community.chat_models import ChatOllama
from langchain_openai import ChatOpenAI
import json


class AIPrioritizer:
    def __init__(self, use_ollama: bool = True, model_name: str = "llama3"):
        self.use_ollama = use_ollama
        self.model_name = model_name
        self.llm = self._init_llm()

    def _init_llm(self):
        if self.use_ollama:
            return ChatOllama(model=self.model_name, temperature=0.3)
        else:
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise ValueError("OPENAI_API_KEY environment variable not set")
            return ChatOpenAI(model=self.model_name, api_key=api_key, temperature=0.3)

    def _build_prompt(self) -> ChatPromptTemplate:
        system_prompt = """你是一个专业的任务优先级分析师。你的任务是分析给定的任务列表及其依赖关系，为每个任务分配优先级。

优先级等级定义：
- 最高 (highest): 紧急且重要，必须立即处理，通常是阻塞其他任务的关键任务
- 高 (high): 重要且有明确截止日期，需要尽快处理
- 中 (medium): 重要但可以稍晚处理，或截止日期较远
- 低 (low): 不太重要，可以在高优先级任务完成后处理
- 最低 (lowest): 最不重要，可以随时处理或延后

分析时需要考虑的因素：
1. 截止日期：越近的截止日期优先级越高
2. 依赖关系：被其他任务依赖的任务优先级应该更高
3. 预估工时：考虑工时与截止日期的关系
4. 任务描述中的重要性线索

输出格式要求：
你必须输出一个JSON数组，每个元素包含：
- task_id: 任务ID (整数)
- priority: 优先级等级 (highest, high, medium, low, lowest)
- reason: 简短的优先级分配理由

示例输出：
[
    {"task_id": 1, "priority": "highest", "reason": "截止日期最近，且被任务2依赖"},
    {"task_id": 2, "priority": "high", "reason": "截止日期较近，依赖任务1完成"}
]

只输出JSON，不要有其他解释性文字。"""

        user_prompt = """以下是任务列表和它们的依赖关系：

任务列表：
{tasks_info}

依赖关系：
{dependencies_info}

请分析这些任务，并为每个任务分配优先级。"""

        return ChatPromptTemplate.from_messages([
            ("system", system_prompt),
            ("human", user_prompt)
        ])

    def _format_tasks_info(self, tasks: List[Dict[str, Any]]) -> str:
        lines = []
        for task in tasks:
            line = f"任务ID: {task['id']}"
            line += f"\n  标题: {task['title']}"
            if task.get('description'):
                line += f"\n  描述: {task['description']}"
            if task.get('deadline'):
                line += f"\n  截止日期: {task['deadline']}"
            if task.get('estimated_hours'):
                line += f"\n  预估工时: {task['estimated_hours']}小时"
            lines.append(line)
        return "\n\n".join(lines)

    def _format_dependencies_info(self, tasks: List[Dict[str, Any]], db) -> str:
        lines = []
        for task in tasks:
            dependencies = db.get_task_dependencies(task['id'])
            if dependencies:
                dep_titles = []
                for dep_id in dependencies:
                    dep_task = db.get_task(dep_id)
                    if dep_task:
                        dep_titles.append(f"{dep_task['title']} (ID: {dep_id})")
                lines.append(f"任务 '{task['title']}' (ID: {task['id']}) 依赖于: {', '.join(dep_titles)}")
        
        if not lines:
            return "暂无依赖关系"
        return "\n".join(lines)

    def prioritize_tasks(self, tasks: List[Dict[str, Any]], db) -> List[Dict[str, Any]]:
        if not tasks:
            return []

        priority_order_map = {
            'highest': 0,
            'high': 1,
            'medium': 2,
            'low': 3,
            'lowest': 4
        }

        prompt = self._build_prompt()
        chain = prompt | self.llm | JsonOutputParser()

        tasks_info = self._format_tasks_info(tasks)
        dependencies_info = self._format_dependencies_info(tasks, db)

        try:
            result = chain.invoke({
                "tasks_info": tasks_info,
                "dependencies_info": dependencies_info
            })

            if isinstance(result, list):
                priority_map = {}
                for item in result:
                    if isinstance(item, dict) and 'task_id' in item and 'priority' in item:
                        priority_map[item['task_id']] = {
                            'priority': item.get('priority', 'medium'),
                            'reason': item.get('reason', '')
                        }

                for task in tasks:
                    task_info = priority_map.get(task['id'], {})
                    task['priority'] = task_info.get('priority', 'medium')
                    task['priority_reason'] = task_info.get('reason', '')

                sorted_tasks = sorted(
                    tasks,
                    key=lambda x: priority_order_map.get(x.get('priority', 'medium'), 2)
                )

                return sorted_tasks
            else:
                raise ValueError(f"Unexpected result format: {type(result)}")

        except Exception as e:
            print(f"AI prioritization error: {e}")
            return self._fallback_prioritize(tasks, db)

    def _fallback_prioritize(self, tasks: List[Dict[str, Any]], db) -> List[Dict[str, Any]]:
        from datetime import datetime

        task_scores = {}
        today = datetime.now().date()

        for task in tasks:
            score = 0

            if task.get('deadline'):
                try:
                    deadline = datetime.strptime(task['deadline'], "%Y-%m-%d").date()
                    days_until = (deadline - today).days
                    if days_until <= 0:
                        score += 100
                    elif days_until <= 2:
                        score += 80
                    elif days_until <= 7:
                        score += 60
                    elif days_until <= 14:
                        score += 40
                    else:
                        score += 20
                except:
                    score += 30

            dependents = db.get_task_dependents(task['id'])
            score += len(dependents) * 20

            if task.get('estimated_hours'):
                hours = task['estimated_hours']
                if hours > 40:
                    score += 10
                elif hours > 20:
                    score += 5

            task_scores[task['id']] = score

        sorted_tasks = sorted(tasks, key=lambda x: task_scores.get(x['id'], 0), reverse=True)

        for i, task in enumerate(sorted_tasks):
            if i == 0:
                task['priority'] = 'highest'
            elif i <= len(sorted_tasks) * 0.2:
                task['priority'] = 'high'
            elif i <= len(sorted_tasks) * 0.5:
                task['priority'] = 'medium'
            elif i <= len(sorted_tasks) * 0.8:
                task['priority'] = 'low'
            else:
                task['priority'] = 'lowest'
            task['priority_reason'] = '基于规则的回退排序'

        return sorted_tasks
