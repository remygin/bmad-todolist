# Source from the RUN root or a subdirectory of its repository.
bmad_root=$PWD
while [ ! -d "$bmad_root/.hgsdlc/nodes" ] && [ "$bmad_root" != / ]; do
  bmad_root=$(dirname "$bmad_root")
done
bmad_uv="$bmad_root/.hgsdlc/bmad-uv"
if [ ! -s "$bmad_uv/python" ] || [ ! -d "$bmad_uv/wheels" ]; then
  echo 'Missing BMAD offline environment. Check command-baseline.' >&2
  return 1
fi
export UV_PYTHON="$(cat "$bmad_uv/python")"
export UV_CACHE_DIR="$bmad_uv/cache" UV_FIND_LINKS="$bmad_uv/wheels"
export UV_OFFLINE=true UV_NO_INDEX=true
unset bmad_root bmad_uv
