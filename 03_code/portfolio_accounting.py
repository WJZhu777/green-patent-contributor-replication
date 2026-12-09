"""Exact percentage-point accounting on a fixed issuer frame."""
import numpy as np

TOL = 1e-10

def parts(a, b):
    """Columns: within, shared-weight shift, observed entrant, observed exiter.
    Common-firm weights sum to one among common firms in EACH period. Each
    one-sided group is compared with the common-firm green rate at its endpoint.
    """
    n0,g0 = a[:,1],a[:,2]
    n1,g1 = b[:,1],b[:,2]
    common = (n0>0) & (n1>0)
    if not common.any():
        return None
    s0,s1 = g0.sum()/n0.sum(),g1.sum()/n1.sum()
    c0,c1 = g0[common].sum()/n0[common].sum(),g1[common].sum()/n1[common].sum()
    p0,p1 = g0[common]/n0[common],g1[common]/n1[common]
    w0,w1 = n0[common]/n0[common].sum(),n1[common]/n1[common].sum()
    contrib = np.zeros((len(a),4))
    contrib[common,0] = (w0+w1)/2*(p1-p0)
    # Centering by a shared reference changes no aggregate weight contribution.
    contrib[common,1] = (w1-w0)*((p0+p1)/2-(c0+c1)/2)
    enters = (n0==0) & (n1>0)
    exits = (n0>0) & (n1==0)
    contrib[enters,2] = (g1[enters]-n1[enters]*c1)/n1.sum()
    contrib[exits,3] = (n0[exits]*c0-g0[exits])/n0.sum()
    between_initial = np.sum((w1-w0)*(p0-c0))
    within_initial = np.sum(w0*(p1-p0))
    interaction = np.sum((w1-w0)*(p1-p0))
    assert abs(contrib.sum()-(s1-s0)) < TOL
    assert abs(between_initial+within_initial+interaction-(c1-c0)) < TOL
    assert abs(contrib[:,1].sum()-between_initial-interaction/2) < TOL
    return contrib*100, between_initial*100, within_initial*100, interaction*100

def summarize(a,b):
    common = (a[:,1]>0) & (b[:,1]>0)
    n0,g0 = a.sum(axis=0)[1:]
    n1,g1 = b.sum(axis=0)[1:]
    out = {"frame":len(a), "n_common":int(common.sum()),
           "n_appear":int(((a[:,1]==0)&(b[:,1]>0)).sum()),
           "n_disappear":int(((a[:,1]>0)&(b[:,1]==0)).sum()),
           "n_neither":int(((a[:,1]==0)&(b[:,1]==0)).sum()),
           "supported":int(common.sum()>=20 and min(n0,n1)>=100)}
    assert sum(out[k] for k in ["n_common","n_appear","n_disappear","n_neither"])==len(a)
    for k,x in enumerate([a,b]):
        apps, known, green = x.sum(axis=0)
        out.update({f"apps{k}":apps, f"known{k}":known, f"green{k}":green,
                    f"green_share{k}_pct":100*green/known if known else np.nan})
    if not min(n0,n1):
        raise ValueError("Insufficient denominator or common firms for decomposition")
    delta = (g1/n1-g0/n0)*100
    out["delta_pp"] = delta
    # Worst-case bounds for unclassified *matched* applications only.
    t0,t1=out["apps0"],out["apps1"]
    out["ipc_lower_pp"] = 100*(g1/t1-(g0+t0-n0)/t0)
    out["ipc_upper_pp"] = 100*((g1+t1-n1)/t1-g0/t0)
    assert out["ipc_lower_pp"]-TOL <= delta <= out["ipc_upper_pp"]+TOL
    calc = parts(a,b)
    if calc is None:
        raise ValueError("Insufficient denominator or common firms for decomposition")
    mat, between0, within0, cross = calc
    out.update(zip(["within_pp","between_pp","appear_pp","disappear_pp"], mat.sum(axis=0)))
    out.update(between_initial_pp=between0, within_initial_pp=within0, interaction_pp=cross)
    changes = b[common,2]*a[common,1]-a[common,2]*b[common,1]
    for lab,v in [("up",changes>0),("flat",changes==0),("down",changes<0)]:
        out[f"common_{lab}"]=int(v.sum())
    both5=(a[common,1]>=5)&(b[common,1]>=5)
    out["common_min5"]=int(both5.sum())
    out["common_min5_up"]=int(np.sum((changes>0)&both5))
    out["common_equal_change_pp"]=100*np.mean(b[common,2]/b[common,1]-a[common,2]/a[common,1])
    return out
