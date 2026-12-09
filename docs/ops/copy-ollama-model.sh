#!/bin/sh
# E6-k8: kopia modelu Ollamy z wolumenu aip_ollama (projekt aip-bench – modele z pomiarów i Z8) do aip_ollama_prod (produkcja),
# bez internetu. Kopiuje manifest i tylko bloby z manifestu (warstwy + config), obrazem aip-pytest:local bez sieci.
# Kontrola: skrót sha256 manifestu w obu wolumenach (Ollama pokazuje jego 12 pierwszych znaków jako ID w `ollama list`).
# Użycie: sh docs/ops/copy-ollama-model.sh gemma3:4b
# Kody wyjścia: 0 skopiowane i zgodne; 1 brak modelu w aip_ollama; 2 różne skróty po kopii; 3 brak wolumenu albo obrazu.
set -eu
MODEL="${1:?podaj model, np. gemma3:4b}"
SRC=${COPY_OLLAMA_SRC:-aip_ollama}
DST=${COPY_OLLAMA_DST:-aip_ollama_prod}
IMAGE=${COPY_OLLAMA_IMAGE:-aip-pytest:local}

docker volume inspect "$SRC" >/dev/null 2>&1 || { echo "brak wolumenu $SRC" >&2; exit 3; }
docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "brak obrazu $IMAGE" >&2; exit 3; }
docker volume create "$DST" >/dev/null

docker run --rm -i --network none --user 0 -e MODEL="$MODEL" \
    -v "$SRC":/src:ro -v "$DST":/dst "$IMAGE" python - <<'PY'
import hashlib, json, os, shutil, sys
name, _, tag = os.environ["MODEL"].partition(":")
rel = os.path.join("models", "manifests", "registry.ollama.ai", "library", name, tag or "latest")
src = os.path.join("/src", rel)
if not os.path.isfile(src):
    print(f"brak modelu {os.environ['MODEL']} w wolumenie źródłowym ({rel})", file=sys.stderr)
    sys.exit(1)
manifest = json.load(open(src, encoding="utf-8"))
digests = [manifest["config"]["digest"]] + [layer["digest"] for layer in manifest["layers"]]
os.makedirs("/dst/models/blobs", exist_ok=True)
for digest in digests:
    blob = digest.replace(":", "-")
    s, d = os.path.join("/src/models/blobs", blob), os.path.join("/dst/models/blobs", blob)
    if os.path.exists(d) and os.path.getsize(d) == os.path.getsize(s):
        print(f"  jest      {blob[:19]}  {os.path.getsize(s) / 2**20:9.1f} MiB")
        continue
    shutil.copyfile(s, d + ".part")
    os.replace(d + ".part", d)
    print(f"  skopiowany {blob[:19]}  {os.path.getsize(d) / 2**20:9.1f} MiB")
dst = os.path.join("/dst", rel)
os.makedirs(os.path.dirname(dst), exist_ok=True)
shutil.copyfile(src, dst)
for digest in digests:                                   # bloby po kopii: skrót = nazwa pliku
    path = os.path.join("/dst/models/blobs", digest.replace(":", "-"))
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if "sha256:" + h.hexdigest() != digest:
        print(f"blob {digest} uszkodzony po kopii", file=sys.stderr)
        sys.exit(2)
a = hashlib.sha256(open(src, "rb").read()).hexdigest()
b = hashlib.sha256(open(dst, "rb").read()).hexdigest()
print(f"manifest {os.environ['MODEL']}: źródło {a[:12]}, cel {b[:12]}")
sys.exit(0 if a == b else 2)
PY
# kontrola niezależna od skryptu wyżej (bez -i Python nie dostałby kodu i skończyłby się kodem 0 – 9.12)
name=${MODEL%%:*}; tag=${MODEL#*:}; [ "$tag" = "$MODEL" ] && tag=latest
docker run --rm --network none -v "$DST":/dst:ro "$IMAGE" test -s "/dst/models/manifests/registry.ollama.ai/library/$name/$tag"     || { echo "po kopii brak manifestu $MODEL w $DST" >&2; exit 2; }
echo "ok: $MODEL w $DST"
