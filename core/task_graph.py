class GraphError(ValueError):
    pass


def check_graph(tasks):
    ids = [task.id for task in tasks]
    if not ids:
        raise GraphError("task graph is empty")
    if len(set(ids)) != len(ids):
        raise GraphError("duplicate task id")

    children = {}
    waiting = {}
    for task in tasks:
        children[task.id] = []
        waiting[task.id] = len(task.dependencies)

    for task in tasks:
        for parent in task.dependencies:
            if parent not in children:
                raise GraphError(f"unknown dependency {parent} in {task.id}")
            children[parent].append(task.id)

    queue = [task_id for task_id in ids if waiting[task_id] == 0]
    order = []
    while queue:
        current = queue.pop(0)
        order.append(current)
        for child in children[current]:
            waiting[child] -= 1
            if waiting[child] == 0:
                queue.append(child)

    if len(order) != len(ids):
        raise GraphError("task graph has a cycle")
    return order
