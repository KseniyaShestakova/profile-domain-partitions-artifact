"""Independent NumPy reference for the portable native fitting/sampling backend.

Historical sklearn partitions remain a separate compatibility target. This
module does not call native code and does not change the published experiments.
"""
import numpy as np


def features(D, P):
    H = np.sqrt(P / np.maximum(P.sum(axis=1, keepdims=True), 1))
    L = np.log1p(D)
    L /= np.maximum(np.sqrt(np.mean(L * L, axis=0)), 1)
    return np.column_stack([H, L])


def embedding(D, P, projection, preserve=True):
    Z = features(D, P) @ projection
    if preserve:
        A = D / np.maximum(np.sqrt(np.mean(D * D, axis=0)), 1)
        Z = np.column_stack([Z, A])
    return Z


def nearest(Z, centers, stable=False):
    labels = np.empty(len(Z), np.uint32)
    norms = np.sum(centers * centers, axis=1)
    for start in range(0, len(Z), 4096):
        scores = -2 * Z[start:start+4096] @ centers.T + norms
        if stable:
            minimum = scores.min(axis=1,keepdims=True)
            labels[start:start+4096] = np.argmax(scores <= minimum + 1e-10*np.maximum(1,np.abs(minimum)),axis=1)
        else:
            labels[start:start+4096] = np.argmin(scores,axis=1)
    return labels


def repair(labels, K):
    labels = labels.copy()
    for empty in np.flatnonzero(np.bincount(labels, minlength=K) == 0):
        counts = np.bincount(labels, minlength=K)
        donor = np.argmax(counts)
        labels[np.flatnonzero(labels == donor)[-1]] = empty
    return labels


def assign(D, P, projection, centers, preserve=True, heavy=0, stable=False):
    Z = embedding(D, P, projection, preserve)
    return finish_labels(Z,D,centers,heavy,stable)


def finish_labels(Z,D,centers,heavy,stable):
    order = np.argsort(-D.sum(axis=1), kind='stable') if heavy else np.arange(len(D))
    labels = nearest(Z, centers, stable)
    tail = repair(labels[order[heavy:]], len(centers))
    labels[order[:heavy]] = np.arange(heavy)
    labels[order[heavy:]] = tail + heavy
    return labels


def fit(D, P, K=64, rank=16, fit_rows=32768, iterations=25, preserve=True, protect=False):
    K = min(K, len(D))
    heavy = K // 4 if protect else 0
    X = features(D, P)
    _, vectors = np.linalg.eigh(X.T @ X, UPLO='U')
    rank = min(rank, X.shape[1], len(D))
    projection = vectors[:, -rank:][:, ::-1].copy()
    signs = np.sign(projection[np.argmax(np.abs(projection), axis=0), np.arange(rank)])
    projection *= signs
    Z = X @ projection
    if preserve:
        A = D / np.maximum(np.sqrt(np.mean(D * D, axis=0)), 1)
        Z = np.column_stack([Z, A])
    order = np.argsort(-D.sum(axis=1), kind='stable') if heavy else np.arange(len(D))
    tail = order[heavy:]
    m = min(len(tail), max(fit_rows, K-heavy))
    train = Z[tail[np.arange(m) * len(tail) // m]]
    centers = np.empty((K-heavy, Z.shape[1]))
    distance = np.full(m, np.inf)
    selected = 0
    for b in range(K-heavy):
        centers[b] = train[selected]
        distance = np.minimum(distance, np.sum((train - train[selected])**2, axis=1))
        selected = np.argmax(distance)
        maximum = distance[selected]
        selected = np.flatnonzero(distance >= maximum-1e-10*max(1,maximum))[0]
    previous = None
    for _ in range(iterations):
        labels = repair(nearest(train, centers, True), len(centers))
        if previous is not None and np.array_equal(labels, previous):
            break
        previous = labels
        centers.fill(0)
        np.add.at(centers, labels, train)
        centers /= np.bincount(labels, minlength=len(centers))[:, None]
    return finish_labels(Z,D,centers,heavy,True), projection, centers


def allocate(counts, budget):
    counts = np.asarray(counts, np.int64)
    assert len(counts) <= budget <= counts.sum()
    take = np.ones(len(counts), dtype=np.int64)
    while take.sum() < budget:
        remaining = budget-int(take.sum())
        capacity = counts-take
        active = capacity > 0
        weights = np.sqrt(counts)*active
        ideal = remaining*weights/weights.sum()
        added = np.minimum(capacity, np.floor(ideal).astype(np.int64))
        if added.sum() == 0:
            order = np.argsort(-np.where(active, ideal, -1), kind='stable')
            added[order[:remaining]] = 1
        take += added
    return take


class Random:
    mask = (1 << 64)-1
    def __init__(self, seed):
        self.state = int(seed)
    def next(self):
        self.state = (self.state + 0x9e3779b97f4a7c15) & self.mask
        z = self.state
        z = ((z ^ (z >> 30))*0xbf58476d1ce4e5b9) & self.mask
        z = ((z ^ (z >> 27))*0x94d049bb133111eb) & self.mask
        return z ^ (z >> 31)
    def below(self, n):
        threshold = (1 << 64) % int(n)
        while True:
            r = self.next()
            if r >= threshold:
                return r % int(n)


def sample(blocks, context, budget, seed=17, uniform=False):
    n = len(context)
    budget = min(n, budget)
    shift = 0
    if uniform or budget == n:
        labels = np.zeros(n, np.int64)
        counts = np.array([n])
        take = np.array([budget])
    else:
        limit = max(1, budget//2)
        while True:
            codes = context.astype(np.int64).copy()
            if shift > 8:
                codes %= limit
            else:
                for b in blocks.T:
                    coarse = (b.astype(np.int64)+1)//(2**shift)
                    codes = codes*(int(coarse.max())+1)+coarse
            _, labels, counts = np.unique(codes, return_inverse=True, return_counts=True)
            if len(counts) <= limit:
                break
            shift += 1
        take = allocate(counts, budget)
    order = np.argsort(labels, kind='stable')
    offsets = np.r_[0, np.cumsum(counts)]
    rng = Random(seed)
    selected, weights = [], []
    for g, (count, k) in enumerate(zip(counts, take)):
        swaps = {}
        for j in range(int(k)):
            chosen = j
            if k < count:
                at = j + rng.below(count-j)
                chosen = swaps.get(at, at)
                swaps[at] = swaps.get(j, j)
            selected.append(order[offsets[g]+chosen])
            weights.append(float(count)/k)
    return np.array(selected, np.uint64), np.array(weights), labels, counts, take, shift
