import sqlite3
import json
from datetime import datetime
from typing import List, Dict, Optional, Any


class TaskDatabase:
    def __init__(self, db_path: str = "tasks.db"):
        self.db_path = db_path
        self.init_database()

    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_database(self):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                deadline TEXT,
                estimated_hours REAL,
                priority TEXT DEFAULT 'medium',
                priority_order INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS dependencies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                depends_on_id INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (task_id) REFERENCES tasks (id),
                FOREIGN KEY (depends_on_id) REFERENCES tasks (id),
                UNIQUE (task_id, depends_on_id)
            )
        ''')

        conn.commit()
        conn.close()

    def add_task(self, title: str, description: str, deadline: str, estimated_hours: float) -> int:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO tasks (title, description, deadline, estimated_hours)
            VALUES (?, ?, ?, ?)
        ''', (title, description, deadline, estimated_hours))
        
        task_id = cursor.lastrowid
        
        cursor.execute('SELECT COUNT(*) FROM tasks')
        count = cursor.fetchone()[0]
        cursor.execute('UPDATE tasks SET priority_order = ? WHERE id = ?', (count, task_id))
        
        conn.commit()
        conn.close()
        return task_id

    def get_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM tasks WHERE id = ?', (task_id,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return dict(row)
        return None

    def get_all_tasks(self) -> List[Dict[str, Any]]:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT * FROM tasks 
            ORDER BY priority_order ASC, created_at DESC
        ''')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def update_task(self, task_id: int, **kwargs) -> bool:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        valid_fields = ['title', 'description', 'deadline', 'estimated_hours', 'priority', 'priority_order']
        update_fields = []
        values = []
        
        for field, value in kwargs.items():
            if field in valid_fields:
                update_fields.append(f'{field} = ?')
                values.append(value)
        
        if not update_fields:
            conn.close()
            return False
        
        values.append(datetime.now().isoformat())
        values.append(task_id)
        
        query = f'''
            UPDATE tasks 
            SET {', '.join(update_fields)}, updated_at = ?
            WHERE id = ?
        '''
        
        cursor.execute(query, values)
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected > 0

    def delete_task(self, task_id: int) -> bool:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('DELETE FROM dependencies WHERE task_id = ? OR depends_on_id = ?', (task_id, task_id))
        cursor.execute('DELETE FROM tasks WHERE id = ?', (task_id,))
        
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected > 0

    def add_dependency(self, task_id: int, depends_on_id: int) -> bool:
        if task_id == depends_on_id:
            return False
        
        if self._would_cause_cycle(task_id, depends_on_id):
            return False
        
        conn = self.get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                INSERT INTO dependencies (task_id, depends_on_id)
                VALUES (?, ?)
            ''', (task_id, depends_on_id))
            conn.commit()
            conn.close()
            return True
        except sqlite3.IntegrityError:
            conn.close()
            return False

    def remove_dependency(self, task_id: int, depends_on_id: int) -> bool:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            DELETE FROM dependencies 
            WHERE task_id = ? AND depends_on_id = ?
        ''', (task_id, depends_on_id))
        
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected > 0

    def get_task_dependencies(self, task_id: int) -> List[int]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT depends_on_id FROM dependencies 
            WHERE task_id = ?
        ''', (task_id,))
        
        rows = cursor.fetchall()
        conn.close()
        return [row[0] for row in rows]

    def get_task_dependents(self, task_id: int) -> List[int]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT task_id FROM dependencies 
            WHERE depends_on_id = ?
        ''', (task_id,))
        
        rows = cursor.fetchall()
        conn.close()
        return [row[0] for row in rows]

    def get_all_dependencies(self) -> List[Dict[str, Any]]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM dependencies')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def _would_cause_cycle(self, task_id: int, depends_on_id: int) -> bool:
        visited = set()
        queue = [depends_on_id]
        
        while queue:
            current = queue.pop(0)
            if current == task_id:
                return True
            if current in visited:
                continue
            visited.add(current)
            
            dependencies = self.get_task_dependencies(current)
            queue.extend(dependencies)
        
        return False

    def reorder_priorities(self, task_order: List[int]) -> bool:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        for index, task_id in enumerate(task_order):
            cursor.execute('''
                UPDATE tasks SET priority_order = ? WHERE id = ?
            ''', (index, task_id))
        
        conn.commit()
        conn.close()
        return True
