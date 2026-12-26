"""Conservative, merge-only cleanup with the same barriers as Simplify."""
from .candidates import candidates, shortlist
from ..geometry.topology import commit, merge_faces
from ..geometry.constraints import warped


def merge_batch(mesh, batch):
    pairs = [(mesh.faces[a], mesh.faces[b]) for a, b in (c.indices for c in batch)]
    for a, b in pairs:
        active = mesh.faces.active in (a, b)
        selected = a.select and b.select
        face = merge_faces(mesh, a, b, average=True)
        face.select_set(selected)
        if active:
            mesh.faces.active = face


def clean_planes(bm, angle, selected_only):
    """Retry failed groups in smaller batches. Recompute normals after each success."""
    start = len(bm.faces)
    while True:
        pool = []
        for item in candidates(bm, (), False, False, True, angle):
            a, b = (bm.faces[i] for i in item.indices)
            if selected_only and not (a.select and b.select):
                continue
            if warped(a) or warped(b) or a.normal.angle(b.normal, 4.) > angle:
                continue
            pool.append(item)
        while pool:
            batch, = shortlist(bm, pool, {"merge": len(pool)})
            while batch:
                try:
                    commit(bm, lambda mesh: merge_batch(mesh, batch))
                    break
                except (ValueError, RuntimeError):
                    if len(batch) == 1:
                        pool.remove(batch[0])
                    batch = batch[:len(batch)//2]
            if batch:
                break
        else:
            return start - len(bm.faces)
