"""Embed the material's referenced base-color texture for a glTF preview."""

from io import BytesIO
import math

import cache
from asset_export import pointer_record
from exports import decode_pixels, texture_bytes


BASE_MAPS = ('_BaseColorTex', '_BaseMap', '_MainTex', '_BaseColorTex0', '_BaseColorTex11',
             '_BaseColorTex1', '_BaseColorTex3')
BASE_COLORS = ('_BaseColor0', '_BaseColor', '_BaseCol', '_Color', '_FurColor')
ELROND_CAB = 'cab-9265f523b828a9b0e7cf47764f7edcf9'
ELROND_HAIR = '-3429456445134986058'
HELPER_MATERIALS = {'M_Common_CharacterProxyShadow', 'M_WaterInteractor',
                    'M_OcclusionReceiverMat', 'M_NPCCapsuleShadow'}
WRAP = {0: 10497, 1: 33071, 2: 33648, 3: 33071}


def helper_material(ref):
    name = ref.get('name') or ''
    return name in HELPER_MATERIALS or name.startswith('M_OcclusionMat_')


def material_pointer(lib, bundle, sf, ptr):
    return pointer_record(lib, bundle, sf, ptr['m_FileID'], ptr['m_PathID'])


class PreviewMaterials:
    def __init__(self, lib, writer, include_textures, warnings):
        self.lib = lib
        self.writer = writer
        self.include_textures = include_textures
        self.warnings = warnings
        self.materials = {}
        self.textures = {}

    def texture(self, ref):
        if ref.get('type') != 'Texture2D':
            raise ValueError(f"base color Texture2D unavailable ({ref['status']})")
        key = (ref['bundle'], ref['path_id'])
        if key not in self.textures:
            sf = self.lib.load(key[0])
            obj = sf.objects[int(key[1])]
            row = cache.texture_info(obj, sf.environment, ref['name'])
            data, wrap = texture_bytes(sf, obj, row)
            image = decode_pixels(data, row[1], row[2], row[3])
            with BytesIO() as png:
                image.save(png, format='PNG', compress_level=2)
                image_id = self.writer.add('images', dict(name=ref['name'], mimeType='image/png',
                                                          bufferView=self.writer.view(png.getvalue())))
            sampler = dict(wrapS=WRAP.get(wrap[0], 10497), wrapT=WRAP.get(wrap[1], 10497))
            samplers = self.writer.doc.get('samplers', [])
            sampler_id = (samplers.index(sampler) if sampler in samplers
                          else self.writer.add('samplers', sampler))
            self.textures[key] = self.writer.add('textures', dict(source=image_id, sampler=sampler_id))
        return self.textures[key]

    def get(self, ref, uv_channels):
        if ref['status'] == 'null':
            return None
        key = (ref.get('bundle'), ref.get('cab'), ref['path_id'], tuple(uv_channels))
        if key in self.materials:
            return self.materials[key]
        try:
            index = self.build(ref, uv_channels)
        except Exception as exc:
            self.warnings.append(dict(reason='material_preview_unavailable', material=ref,
                                      error=f'{type(exc).__name__}: {exc}'))
            index = None
        self.materials[key] = index
        return index

    def build(self, ref, uv_channels):
        if ref.get('type') != 'Material':
            raise ValueError(f"Material unavailable ({ref['status']})")
        bundle, pid = ref['bundle'], ref['path_id']
        sf = self.lib.load(bundle)
        fields = sf.objects[int(pid)].read_typetree()
        saved = fields['m_SavedProperties']
        tex_environments = dict(saved['m_TexEnvs'])
        floats = dict(saved['m_Floats'])
        colors = dict(saved['m_Colors'])
        color = next((colors[name] for name in BASE_COLORS if name in colors), None)
        factor = [max(0., min(1., color[c])) if math.isfinite(color[c]) else 1. for c in 'rgba'] if color else [1.] * 4
        shader = material_pointer(self.lib, bundle, sf, fields['m_Shader'])
        pbr = dict(baseColorFactor=factor, metallicFactor=0., roughnessFactor=1.)
        result = dict(name=fields['m_Name'], pbrMetallicRoughness=pbr,
                      extras=dict(unityMaterial=ref, unityShader=shader))
        if (floats.get('_SrcBlend'), floats.get('_DstBlend')) == (5., 10.):
            result['alphaMode'] = 'BLEND'
        elif floats.get('_AlphaClip') == 1.:
            cutoff = floats.get('_Cutoff', 0.5)
            result.update(alphaMode='MASK', alphaCutoff=max(0., cutoff) if math.isfinite(cutoff) else 0.5)
        cull = next((floats[k] for k in ('_CullModeForChar', '_CullMode', '_Cull') if k in floats), None)
        hair = (shader.get('cab') == ELROND_CAB and shader['path_id'] == ELROND_HAIR)
        if cull == 0 or hair:
            result['doubleSided'] = True

        slot = next((name for name in BASE_MAPS if name in tex_environments
                     and tex_environments[name]['m_Texture']['m_PathID']), None)
        if slot:
            tex = tex_environments[slot]
            image_ref = material_pointer(self.lib, bundle, sf, tex['m_Texture'])
            result['extras'].update(unityBaseColorSlot=slot, unityBaseColorTexture=image_ref)
            uv = 1 if hair and slot == '_BaseColorTex' else 0
            if self.include_textures:
                try:
                    if uv not in uv_channels:
                        raise ValueError(f'missing source UV{uv}')
                    sx, sy = (tex['m_Scale'][k] for k in 'xy')
                    ox, oy = (tex['m_Offset'][k] for k in 'xy')
                    if not all(map(math.isfinite, (sx, sy, ox, oy))):
                        raise ValueError('non-finite texture scale or offset')
                    info = dict(index=self.texture(image_ref), texCoord=uv_channels.index(uv))
                except Exception as exc:
                    self.warnings.append(dict(reason='base_color_preview_unavailable', material=ref,
                                              texture=image_ref, error=f'{type(exc).__name__}: {exc}'))
                else:
                    if (sx, sy, ox, oy) != (1., 1., 0., 0.):
                        # Convert Unity's bottom-origin UV transform after v -> 1-v.
                        transform = dict(scale=[sx, sy], offset=[ox, 1 - sy - oy])
                        info['extensions'] = {'KHR_texture_transform': transform}
                        self.writer.doc['extensionsUsed'] = ['KHR_texture_transform']
                    pbr['baseColorTexture'] = info
        return self.writer.add('materials', result)
