# 采集面污染识别
from statistics import fmean, pstdev
def classify(state, metrics, factors, uid, config):
    for name in ("background", "temp"):
        low, high = state["clean"][name]
        if not low <= metrics[name] <= high:
            return "excluded"
    history = state["trend"]
    history.append([factors, uid])
    del history[:-config["trend_size"]]
    if len(history) < config["trend_size"]:
        return "collecting"
    components = zip(*(sample for sample, _ in history), strict=True)
    losses = [1 - fmean(values) for values in components]
    scatter = pstdev(losses)
    threshold = config["min_loss"]
    if scatter < config["spread"]:
        return "film" if min(losses) >= threshold else "clear"
    if max(losses) < threshold:
        return "clear"
    snr_loss, point_loss, contrast_loss = losses
    if point_loss >= threshold and max(snr_loss, contrast_loss) < threshold:
        owners = {user for sample, user in history if user and 1 - sample[1] >= threshold}
        if len(owners) < 2:
            return "unconfirmed"
    return "spot"
