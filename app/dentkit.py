"""dentkit — boîte à outils géométrique de l'atelier STL.

Disponible dans le bac à sable : `import dentkit as dk`.
Unités : mm. Jeu > 0 = espace, jeu < 0 = interpénétration.
"""
from __future__ import annotations

import numpy as np
import trimesh
from scipy.spatial import cKDTree

__all__ = ["load", "save", "info", "clearance", "deviation", "min_thickness", "symmetry_plane",
           "mirror", "union", "difference", "intersection", "render"]


# ------------------------------------------------------------------ entrées / sorties
def load(path: str) -> trimesh.Trimesh:
    """Charge un maillage (STL/PLY/OBJ) en un seul Trimesh, sommets fusionnés."""
    m = trimesh.load(path, force="mesh")
    m.merge_vertices()
    return m


def save(mesh: trimesh.Trimesh, path: str) -> dict:
    """Exporte en STL binaire et renvoie le résumé du maillage écrit."""
    mesh.export(path)
    return info(mesh)


def info(mesh: trimesh.Trimesh) -> dict:
    """Résumé chiffré : faces, étanchéité, composantes, volume, boîte englobante."""
    lo, hi = mesh.bounds
    return {
        "faces": int(len(mesh.faces)),
        "sommets": int(len(mesh.vertices)),
        "etanche": bool(mesh.is_watertight),
        "composantes": int(mesh.body_count),
        "volume_mm3": round(float(mesh.volume), 2) if mesh.is_watertight else None,
        "aire_mm2": round(float(mesh.area), 2),
        "min": [round(float(x), 3) for x in lo],
        "max": [round(float(x), 3) for x in hi],
        "dimensions": [round(float(x), 3) for x in hi - lo],
    }


# ------------------------------------------------------------------ mesures
def clearance(a: trimesh.Trimesh, b: trimesh.Trimesh, max_points: int = 20000, seed: int = 0):
    """Jeu signé des sommets de `a` par rapport à la surface de `b`.

    Renvoie (indices, jeu) : indices des sommets de `a` mesurés, jeu en mm
    (négatif = le sommet est derrière la surface de `b`, donc interférence).
    Le signe vient de la normale de `b` au point le plus proche : il reste valable
    sur un scan ouvert, mais suppose des normales de `b` orientées vers l'extérieur.
    """
    idx = np.arange(len(a.vertices))
    if len(idx) > max_points:
        idx = np.sort(np.random.default_rng(seed).choice(idx, max_points, replace=False))
    p = a.vertices[idx]
    closest, dist, tri = trimesh.proximity.closest_point(b, p)
    sign = np.sign(np.einsum("ij,ij->i", p - closest, b.face_normals[tri]))
    sign[sign == 0] = 1.0
    return idx, dist * sign


def deviation(before: trimesh.Trimesh, after: trimesh.Trimesh, region=None, n: int = 20000, seed: int = 0) -> dict:
    """Écart entre deux versions d'une surface (contrôle « zone protégée inchangée »).

    region : fonction points(N,3) -> masque booléen, pour limiter le contrôle
    (ex. lambda p: p[:, 2] < z_limite). Les points sont pris sur `before`.
    """
    pts, _ = trimesh.sample.sample_surface(before, n, seed=seed)
    if region is not None:
        pts = pts[np.asarray(region(pts), bool)]
    if len(pts) == 0:
        raise ValueError("Région vide : aucun point de contrôle.")
    # distance exacte point -> surface (un échantillonnage de `after` fausserait le zéro)
    _, d, _ = trimesh.proximity.closest_point(after, pts)
    return {"points": int(len(pts)), "max_mm": round(float(d.max()), 4),
            "moyenne_mm": round(float(d.mean()), 4), "p99_mm": round(float(np.percentile(d, 99)), 4)}


def min_thickness(mesh: trimesh.Trimesh, n: int = 2000, seed: int = 0, max_faces: int = 60000, batch: int = 100):
    """Épaisseur locale par lancer de rayon vers l'intérieur (maillage étanche requis).

    Renvoie (points, épaisseurs). Les rayons sans impact sont exclus.
    Sans moteur Embree, le lancer de rayons de trimesh consomme une mémoire énorme sur un gros
    maillage : au-delà de `max_faces`, la mesure se fait sur une copie simplifiée (les points
    de départ restent pris sur le maillage d'origine) et les rayons partent par lots.
    L'erreur due à la simplification est de l'ordre de quelques centièmes de mm : pour un
    contrôle au seuil près, découper d'abord la zone utile et la mesurer sans simplification.
    """
    if not mesh.is_watertight:
        raise ValueError("min_thickness demande un maillage étanche.")
    pts, fid = trimesh.sample.sample_surface(mesh, n, seed=seed)
    d = -mesh.face_normals[fid]
    target = mesh
    if len(mesh.faces) > max_faces and not trimesh.ray.has_embree:
        target = mesh.simplify_quadric_decimation(face_count=max_faces)
    step = len(pts) if trimesh.ray.has_embree else batch
    keep, thick = [], []
    for i in range(0, len(pts), step):
        o, dd = pts[i:i + step], d[i:i + step]
        loc, ray, _ = target.ray.intersects_location(o + dd * 0.02, dd, multiple_hits=False)
        keep.append(ray + i)
        thick.append(np.linalg.norm(loc - o[ray], axis=1))
    keep = np.concatenate(keep)
    return pts[keep], np.concatenate(thick)


# ------------------------------------------------------------------ symétrie
def _reflection(point, normal):
    n = np.asarray(normal, float)
    n = n / np.linalg.norm(n)
    T = np.eye(4)
    T[:3, :3] = np.eye(3) - 2 * np.outer(n, n)
    T[:3, 3] = 2 * np.dot(point, n) * n
    return T


def symmetry_plane(mesh: trimesh.Trimesh, n: int = 6000, seed: int = 0) -> dict:
    """Plan de symétrie d'une arcade : miroir de l'arcade, recalage ICP sur l'original.

    Un retournement sur un axe du fichier ne suffit pas (le scan n'est pas aligné sur le
    plan sagittal). Renvoie {point, normale, rms_mm} ; rms_mm = résidu de symétrie.
    Une arcade n'est jamais parfaitement symétrique : contrôler ensuite l'alignement
    local sur les dents voisines avant de placer une dent miroir.
    """
    pts, _ = trimesh.sample.sample_surface(mesh, n, seed=seed)
    c = pts.mean(0)
    _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
    tree = cKDTree(pts)
    best = None
    for axis in vt:
        R = _reflection(c, axis)
        q = trimesh.transform_points(pts, R)
        M, _, _ = trimesh.registration.icp(q, pts, max_iterations=60, reflection=False, scale=False)
        T = M @ R
        d, _ = tree.query(trimesh.transform_points(pts, T))
        rms = float(np.sqrt(np.mean(np.sort(d)[: int(0.9 * len(d))] ** 2)))
        if best is None or rms < best[0]:
            best = (rms, T)
    rms, T = best
    w, v = np.linalg.eig(T[:3, :3])
    normal = np.real(v[:, np.argmin(np.abs(w + 1))])
    normal /= np.linalg.norm(normal)
    point = (c + trimesh.transform_points(c[None], T)[0]) / 2
    return {"point": point, "normale": normal, "rms_mm": round(rms, 4)}


def mirror(mesh: trimesh.Trimesh, point, normal) -> trimesh.Trimesh:
    """Symétrique du maillage par rapport au plan (point, normale), faces réorientées."""
    m = mesh.copy()
    m.apply_transform(_reflection(np.asarray(point, float), normal))
    m.invert() if m.is_watertight and m.volume < 0 else None
    if not m.is_watertight:
        m.faces = m.faces[:, ::-1]
    return m


# ------------------------------------------------------------------ booléens
def _bool(op, meshes):
    for m in meshes:
        if not m.is_watertight:
            raise ValueError("Booléen : tous les maillages doivent être étanches.")
    return getattr(trimesh.boolean, op)(list(meshes), engine="manifold")


def union(*meshes):
    """Union booléenne (manifold3d). Les sommets non concernés sont conservés à l'identique."""
    return _bool("union", meshes)


def difference(a, *others):
    """a moins les autres."""
    return _bool("difference", (a, *others))


def intersection(*meshes):
    """Volume commun (utile pour vérifier une interférence : .volume doit valoir 0)."""
    return _bool("intersection", meshes)


# ------------------------------------------------------------------ rendu
_PALETTE = ["#d9d4c7", "#4f8fd6", "#e07b54", "#5fae7a", "#b07cc6", "#d6b84f", "#7a8591"]
_VIEWS = [("perspective", 25, -60), ("dessus +Z", 90, -90), ("face -Y", 0, -90), ("côté +X", 0, 0)]


def render(meshes, path: str, labels=None, colors=None, views=None, max_faces: int = 12000, seed: int = 0) -> str:
    """Image PNG multi-vues pour contrôle visuel.

    meshes : un maillage ou une liste. views : liste de (titre, élévation, azimut).
    Les maillages lourds sont sous-échantillonnés pour l'affichage uniquement.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    if isinstance(meshes, trimesh.Trimesh):
        meshes = [meshes]
    views = views or _VIEWS
    rng = np.random.default_rng(seed)
    lo = np.min([m.bounds[0] for m in meshes], axis=0)
    hi = np.max([m.bounds[1] for m in meshes], axis=0)
    mid, half = (lo + hi) / 2, (hi - lo).max() / 2 * 1.05
    cols = int(np.ceil(np.sqrt(len(views))))
    rows = int(np.ceil(len(views) / cols))
    fig = plt.figure(figsize=(5 * cols, 5 * rows), dpi=100)
    light = np.array([0.3, -0.5, 0.8])
    light /= np.linalg.norm(light)
    for k, (title, elev, azim) in enumerate(views):
        ax = fig.add_subplot(rows, cols, k + 1, projection="3d")
        for i, m in enumerate(meshes):
            f = m.faces
            nrm = m.face_normals
            if len(f) > max_faces:
                keep = rng.choice(len(f), max_faces, replace=False)
                f, nrm = f[keep], nrm[keep]
            base = np.array(matplotlib.colors.to_rgb((colors or _PALETTE)[i % len(colors or _PALETTE)]))
            shade = 0.45 + 0.55 * np.abs(nrm @ light)
            pc = Poly3DCollection(m.vertices[f], facecolors=np.clip(base[None] * shade[:, None], 0, 1),
                                  edgecolors="none", linewidths=0)
            ax.add_collection3d(pc)
        ax.set_xlim(mid[0] - half, mid[0] + half)
        ax.set_ylim(mid[1] - half, mid[1] + half)
        ax.set_zlim(mid[2] - half, mid[2] + half)
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=elev, azim=azim)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
    if labels:
        handles = [plt.Line2D([0], [0], color=(colors or _PALETTE)[i % len(colors or _PALETTE)], lw=6)
                   for i in range(len(meshes))]
        fig.legend(handles, labels, loc="lower center", ncol=min(len(labels), 4), fontsize=9)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path
