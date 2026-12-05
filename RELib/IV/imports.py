# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#      *     *       *                 *       *       *         *    #
#  *      //   ) )      *        *       //    ) ) //   ) )           #
#        //___/ /  //  ___   *    __ *  //    / / //___/ /     *      #
#   *   / __  (   // //___) ) //   ) ) //    / / / ___ (              #
#      //    ) ) // //       //   / / //    / / //   | |   *      *   #
#     //____/ / // ((____   //   / / //____/ / //    | |              #
# BlenDR - Blender scripts to work with R* RAGE/openFormat file types #
# 2024 - 2027 SpicyBung                                               #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

from pathlib import Path

from .wdr import read_drawables, read_wdr, read_wdd, read_wft
from .ide import get_name_hash, read_ide
from .img import read_img, read_img_entry
from .resource import read_resource, read_resource_bytes


MODEL_EXTENSIONS = {'.wdr', '.wdd', '.wft', '.rsc'}


#######################################################
def get_model_name(name):
    return Path(str(name).replace('\\', '/')).stem


#######################################################
def read_model_file(filepath, lod=0):
    filepath = Path(filepath)
    extension = filepath.suffix.lower()
    if extension == '.wdr':
        result = [read_wdr(filepath, lod=lod)]
    elif extension == '.wdd':
        result = read_wdd(filepath, lod=lod)
    elif extension == '.wft':
        result = [read_wft(filepath, lod=lod)]
    elif extension == '.rsc':
        resource = read_resource(filepath)
        resource['source_name_known'] = False
        result = read_drawables(resource, name=filepath.name, lod=lod)
    else:
        raise ValueError(f"Unsupported IV model extension: {extension}")
    for drawable in result:
        if extension == '.wdd' or drawable.get('source_type') == 'wdd':
            drawable['source_name_known'] = False
        elif extension != '.rsc':
            drawable['source_name_known'] = True
        if drawable.get('name_hash') is None and drawable.get('source_name_known'):
            model_name = drawable['name'] if drawable.get('source_name_known') else filepath.name
            drawable['name_hash'] = get_name_hash(get_model_name(model_name))
    return result


#######################################################
def read_archive_models(filepath, name_filter='', max_models=20, lod=0, wanted_hashes=None):
    if max_models < 0:
        raise ValueError("The model limit cannot be negative.")
    archive = read_img(filepath)
    drawables = []
    failures = []
    empty_models = []
    skipped_kinds = {}
    limit_reached = False
    needle = name_filter.casefold()
    for entry in archive['entries']:
        if entry['version'] not in (110, 112):
            kind = str(entry.get('kind', entry['version']))
            skipped_kinds[kind] = skipped_kinds.get(kind, 0) + 1
            continue
        if wanted_hashes is not None and entry.get('original_name'):
            candidate_hash = get_name_hash(get_model_name(entry['original_name']))
            if candidate_hash not in wanted_hashes and entry['name'].lower().endswith('.wdr'):
                continue
        try:
            data = read_img_entry(archive, entry)
            name = entry.get('original_name') or entry['name']
            resource = read_resource_bytes(data, source_name=name)
            resource['source_name_known'] = bool(entry.get('original_name'))
            models = read_drawables(resource, name=name, lod=lod)
            for drawable in models:
                drawable['archive_path'] = str(filepath)
                drawable['archive_offset'] = entry['offset']
                drawable['archive_entry_index'] = entry['index']
                drawable['archive_entry_name'] = name
                name_known = bool(entry.get('original_name') or drawable.get('source_name_known'))
                if drawable.get('source_type') == 'wdd':
                    name_known = False
                drawable['source_name_known'] = name_known
                drawable['archive_entry_name_known'] = bool(entry.get('original_name'))
                if drawable.get('name_hash') is None and name_known:
                    drawable['name_hash'] = get_name_hash(get_model_name(drawable['name']))
                if needle and needle not in drawable['name'].casefold() and needle not in entry['name'].casefold():
                    continue
                if wanted_hashes is not None and drawable.get('name_hash') not in wanted_hashes:
                    continue
                if not drawable.get('geometries'):
                    empty_models.append({'name': drawable['name'], 'offset': entry['offset'], 'lod': lod, 'warnings': drawable.get('warnings', [])})
                    continue
                drawables.append(drawable)
                if max_models and len(drawables) >= max_models:
                    limit_reached = True
                    break
            if limit_reached:
                break
        except (ValueError, OSError) as error:
            failures.append({'entry': entry['name'], 'offset': entry['offset'], 'version': entry['version'], 'error': str(error)})
    report = {
        'source': str(filepath),
        'directory_read': archive.get('directory_read', False),
        'recovery': archive.get('recovery', False),
        'resource_count': len(archive['entries']),
        'model_count': len(drawables),
        'selected_lod': lod,
        'model_limit': max_models,
        'limit_reached': limit_reached,
        'warnings': list(archive.get('warnings', [])),
        'rejected_resources': list(archive.get('errors', [])),
        'failed_entries': failures,
        'empty_models': empty_models,
        'unimported_resource_kinds': skipped_kinds,
    }
    return drawables, report


#######################################################
def read_definition_folder(folder, explicit_path=''):
    if explicit_path:
        paths = [Path(explicit_path)]
    else:
        paths = sorted(path for path in Path(folder).iterdir() if path.is_file() and path.suffix.lower() == '.ide')
    return [read_ide(path) for path in paths]


#######################################################
def read_named_models(folder, wanted_hashes, lod=0, archive_path=''):
    folder = Path(folder)
    models = {}
    failures = []
    candidates = {}

    def add_model(drawable, source):
        name_hash = drawable.get('name_hash')
        if name_hash not in wanted_hashes or not drawable.get('geometries'):
            return
        locations = candidates.setdefault(name_hash, [])
        locations.append({
            'source': str(source),
            'archive_offset': drawable.get('archive_offset'),
            'root_offset': drawable.get('root_offset', 0),
            'name': drawable['name'],
        })
        if len(locations) == 1:
            models[name_hash] = drawable
        else:
            models.pop(name_hash, None)

    for filepath in sorted(folder.rglob('*')):
        if not filepath.is_file() or filepath.suffix.lower() not in MODEL_EXTENSIONS:
            continue
        if filepath.suffix.lower() not in ('.wdd', '.rsc') and get_name_hash(filepath.stem) not in wanted_hashes:
            continue
        try:
            for drawable in read_model_file(filepath, lod=lod):
                add_model(drawable, filepath)
        except (ValueError, OSError) as error:
            failures.append({'source': str(filepath), 'error': str(error)})
    archive_report = None
    if archive_path:
        archive_models, archive_report = read_archive_models(archive_path, max_models=0, lod=lod, wanted_hashes=wanted_hashes)
        for drawable in archive_models:
            add_model(drawable, archive_path)
    duplicates = [
        {'hash': f"{name_hash:08X}", 'candidates': locations}
        for name_hash, locations in candidates.items() if len(locations) > 1
    ]
    return models, {'failed_files': failures, 'ambiguous_model_hashes': duplicates, 'archive': archive_report}
