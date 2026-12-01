"""Current extension owners and their shared runtime connections.

Behavior is exercised by the existing extension, bottle, furniture and guide
suites. Java resource checks remain in the package suite. This static boundary
neither reverses current source nor certifies native or rendered gameplay.
"""
import json
from pathlib import Path

from foundation.source_contract import imported, read_module
from check_localization import check as check_localization, parse_lang, tokens
from build_locale_aliases import PARTIAL_LOCALES
from build_incense_native_entities import outputs as incense_outputs

ROOT = Path(__file__).resolve().parents[1]
SOURCE_GROUPS = {
    'registrationAndTransport': ('bedrock/extension-host.js', 'core/registry.js', 'core/transport.js', 'core/extension-foundation.js',
                                 'core/food-catalog-publisher.js'),
    'bottleIdentity': ('core/extension-content.js', 'core/bottle-display-schema.js', 'core/quality-tooltip.js', 'bedrock/quality-tooltip.js',
                       'core/bottles.js', 'bedrock/bottles.js', 'bedrock/display-projectiles.js',
                       'bedrock/storage-projectile.js', 'core/projectile-parity.js', 'bedrock/molotov.js', 'core/molotov-fire.js'),
    'furnitureLifecycle': ('core/furniture.js', 'bedrock/furniture.js', 'bedrock/holder.js',
                           'bedrock/bar-cabinet.js', 'bedrock/cellar-cabinet.js',
                           'bedrock/circular-rack.js', 'bedrock/tilted-rack.js'),
    'sharedRuntimeServices': ('bedrock/storage-visual-maintenance.js', 'bedrock/stateful-storage-router.js',
                              'bedrock/java-ambient.js', 'bedrock/entity-load.js', 'bedrock/diagnostic-events.js'),
    'optionalEffectProtocol': ('data/effect-icons.js', 'bedrock/effect-bar.js', 'core/effect-bar.js', 'core/custom-effect-definitions.js'),
    'drinkFeedback': ('bedrock/drink-effects.js', 'bedrock/immersion.js', 'bedrock/status-aura.js'),
    'machinesAndDecorations': ('bedrock/machines.js', 'core/machines.js', 'bedrock/decorations.js', 'bedrock/tap-sources.js'),
    'sharedGuide': ('core/cookery-guide-publisher.js', 'data/cookery-guide-payload.js', 'data/guide-navigation.js', 'data/guide-copy.js', 'data/guide-native-names.js'),
    'boardLayoutAndText': ('core/boards.js', 'data/board-font.js', 'core/board-layout.js', 'bedrock/board-text.js', 'bedrock/writing-boards.js'),
    'mixologyLifecycle': ('bedrock/mixology.js',),
    'sharedUtilities': ('core/util.js',),
    'sharedItemLifecycle': ('bedrock/pickup-overflow.js', 'bedrock/natural-break.js', 'bedrock/transactions.js',
                            'bedrock/native-item-storage.js', 'core/native-item-storage.js', 'core/inventory.js',
                            'core/native-storage-anchor.js', 'bedrock/native-storage-pinning.js'),
}
COMPLETE_LOCALE_SOURCES = frozenset('runtime/RP/texts/' + locale + '.lang' for locale in ('en_US', 'zh_CN', 'zh_TW'))
PARTIAL_LOCALE_SOURCES = frozenset('runtime/RP/texts/' + locale + '.lang' for locale in PARTIAL_LOCALES)
LOCALE_SOURCES = COMPLETE_LOCALE_SOURCES | PARTIAL_LOCALE_SOURCES
QUALITY_UP_KEY = 'kaleidoscope_tavern.message.barrel_quality_up'
LAMP_RECIPE = 'runtime/BP/recipes/blue_pendant_lamp_from_dye.json'
GRASS_BOARD_RECIPE = 'runtime/BP/recipes/grass_sandwich_board_from_grass.json'
# Placed Tap product; selected Java MolotovBlock inherits BottleBlock.SHAPE.
PLACED_MOLOTOV = 'runtime/BP/blocks/molotov.json'
# The current board caller owns its UI dependency; baseline_gate validates exact pair/API identity.
BOARD_FORM_MANIFEST = 'runtime/BP/manifest.json'
FURNITURE_BLOCK_SOURCES = frozenset(
    f'runtime/BP/blocks/stool_{color}.json' for color in (
        'black', 'blue', 'brown', 'cyan', 'gray', 'green', 'light_blue', 'light_gray',
        'lime', 'magenta', 'orange', 'pink', 'purple', 'red', 'white', 'yellow',
    )
) | {'runtime/BP/blocks/table.json'}


def runtime_sources():
    from animated_item_render_contract import runtime_sources as animated_runtime_sources
    from painting_geometry import MODELS as painting_models
    return frozenset('runtime/BP/scripts/' + name for group in SOURCE_GROUPS.values() for name in group) | LOCALE_SOURCES | FURNITURE_BLOCK_SOURCES | {LAMP_RECIPE, GRASS_BOARD_RECIPE, PLACED_MOLOTOV, BOARD_FORM_MANIFEST} | {path.relative_to(ROOT).as_posix() for path in incense_outputs()} | animated_runtime_sources() | frozenset(painting_models.values())


def check(root=ROOT, *, syntax=True, localization=True):
    root = Path(root)
    for path, expected in incense_outputs(root).items():
        assert path.is_file() and not path.is_symlink() and path.read_text() == expected, ('Native incense output differs from generator', path)
    modules = {name: read_module(root, 'runtime/BP/scripts/' + name, syntax)
               for group in SOURCE_GROUPS.values() for name in group}
    for name in FURNITURE_BLOCK_SOURCES:
        json.loads((root / name).read_text())
    entrypoint = read_module(root, 'runtime/BP/scripts/main.js', False)
    for module, names in (
        ('./core/registry.js', {'ExtensionRegistry'}),
        ('./bedrock/extension-host.js', {'installExtensionHost'}),
        ('./bedrock/pickup-overflow.js', {'installPickupOverflowEvents'}),
        ('./bedrock/natural-break.js', {'registerNaturalBreak'}),
        ('./bedrock/machines.js', {'setRegistry', 'registerMachineComponents', 'installMachineEvents'}),
        ('./bedrock/decorations.js', {'registerDecorationComponents', 'installDecorationEvents'}),
        ('./bedrock/furniture.js', {'registerFurnitureComponents', 'installFurnitureEvents', 'furnitureDiagnostics'}),
        ('./bedrock/holder.js', {'registerHolderComponents', 'installHolderEvents'}),
        ('./data/cookery-guide-payload.js', {'buildCookeryGuidePayload', 'prepareCookeryGuidePayload'}),
        ('./core/cookery-guide-publisher.js', {'installCookeryGuidePublisher'}),
        ('./bedrock/quality-tooltip.js', {'installQualityTooltipEvents', 'qualityTooltipDiagnostics'}),
        ('./bedrock/mixology.js', {'setMixologyRegistry', 'registerMixologyComponents', 'installMixologyEvents'}),
    ):
        imported(entrypoint, module, names)
    assert entrypoint.count('\n registerNaturalBreak,') == 1, 'Natural destruction registration is disconnected'
    imported(modules['bedrock/natural-break.js'], './native-item-storage.js', {'nativeStoragePlan', 'projectNativeStoredState'})
    imported(modules['bedrock/natural-break.js'], './machine-item-storage.js', {'machineIngredientPlan'})
    imported(modules['bedrock/natural-break.js'], './mixology.js', {'naturalShakerRemoval'})
    assert entrypoint.count('\n installPickupOverflowEvents,') == 1, 'Shared pickup event installation is disconnected'
    imported(modules['bedrock/transactions.js'], './pickup-overflow.js', {'preparePickupOverflow'})
    imported(modules['bedrock/transactions.js'], '../core/inventory.js', {'planInventory', 'commitInventory'})
    imported(modules['bedrock/transactions.js'], './native-item-storage.js', {'nativeStoragePlan'})
    for name in ('withToolWear', 'exchangeBlocks', 'exchangeBlocksToWorld'):
        assert 'export function ' + name + '(' in modules['bedrock/transactions.js'], ('Shared transaction interface missing', name)
    imported(read_module(root, 'runtime/BP/scripts/bedrock/custom-effects.js', False), './pickup-overflow.js', {'blockOverflowPickup', 'startPickupDelay', 'TOMB_PICKUP_UNLOCK'})
    for name in ('preparePickupOverflow', 'startPickupDelay', 'blockOverflowPickup', 'installPickupOverflowEvents'):
        assert 'export function ' + name + '(' in modules['bedrock/pickup-overflow.js'], ('Shared pickup interface missing', name)
    assert entrypoint.count('installExtensionHost(registry)') == 1, 'Current extension host is disconnected'
    assert entrypoint.count('setRegistry(registry)') == 1, 'Current machine registry is disconnected'
    assert '()=>prepareCookeryGuidePayload(registry)' in entrypoint, 'Shared guide publisher is disconnected'
    assert 'installCookeryGuidePublisher(system,()=>prepareCookeryGuidePayload(registry))' in entrypoint, 'Cookery guide publisher is disconnected'
    assert entrypoint.count('setMixologyRegistry(registry)') == 1, 'Mixology registry wiring is disconnected'
    assert '\n registerMixologyComponents,' in entrypoint, 'Mixology startup component registration is disconnected'
    assert '\n installMixologyEvents,' in entrypoint, 'Mixology event installation is disconnected'

    imported(modules['core/board-layout.js'], '../data/board-font.js', {'fontAdvance', 'fontBoldOffset'})
    imported(modules['bedrock/board-text.js'], '../data/board-font.js', {'fontBoldOffset'})
    writing_boards = modules['bedrock/writing-boards.js']
    imported(writing_boards, '../core/boards.js', {'FLOWER_BOARD_TRANSFORMS', 'normalizeBoardData', 'boardRuntimeKey'})
    imported(modules['bedrock/board-text.js'], '../core/board-layout.js', {'boardLayoutOptions', 'splitBoardLines'})
    imported(writing_boards, './board-text.js', {'renderBoardText', 'removeBoardText'})
    imported(modules['bedrock/extension-host.js'], '../core/transport.js', {'ExtensionTransport', 'EVENTS', 'TRANSPORT_LIMITS'})
    imported(modules['bedrock/extension-host.js'], '../core/registry.js', {'CAPABILITIES'})
    imported(modules['core/registry.js'], './extension-content.js', {'installContent'})
    imported(modules['core/registry.js'], './util.js', {'check', 'prepareFreeze', 'finishPreparation'})
    imported(modules['core/furniture.js'], './extension-content.js', {'externalFurnitureDefinition'})
    imported(modules['bedrock/furniture.js'], '../core/furniture.js', {'seatFurniture', 'furnitureBlock', 'seatEntityId'})
    imported(modules['bedrock/furniture.js'], './storage-visual-maintenance.js', {'tickStorageVisuals'})
    imported(modules['bedrock/furniture.js'], './entity-load.js', {'registerEntityLoad'})
    imported(modules['bedrock/holder.js'], './storage-visual-maintenance.js', {'syncStorageVisualPose', 'registerStorageVisualMaintenance'})
    imported(modules['bedrock/holder.js'], './stateful-storage-router.js', {'installStatefulStorageRoutes', 'routeStatefulStorageRedstone'})
    imported(modules['bedrock/circular-rack.js'], './java-ambient.js', {'registerJavaAmbient', 'unregisterJavaAmbient'})
    imported(modules['bedrock/molotov.js'], './diagnostic-events.js', {'registerDiagnosticScriptEvent'})
    assert entrypoint.count('\n registerHolderComponents,') == 1, 'Holder startup registration is disconnected'
    assert entrypoint.count('\n installHolderEvents,') == 1, 'Holder event installation is disconnected'
    assert 'registerStorageVisualMaintenance(tickHolderVisuals)' in modules['bedrock/holder.js'], 'Holder maintenance is disconnected'
    assert '},20);' in modules['bedrock/storage-visual-maintenance.js'], 'Shared visual maintenance cadence differs'
    assert entrypoint.count('\n registerFurnitureComponents,') == 1, 'Furniture startup registration is disconnected'
    assert entrypoint.count('\n installFurnitureEvents,') == 1, 'Furniture event installation is disconnected'
    assert 'system.runInterval(tickFurniture,20)' in modules['bedrock/furniture.js'], 'Furniture maintenance cadence differs'
    recipe=json.loads((root/LAMP_RECIPE).read_text())['minecraft:recipe_shaped']
    assert recipe['pattern']==[' L ','LGL',' L ']
    assert recipe['key']=={'L':{'item':'kaleidoscope_tavern:yellow_pendant_lamp'},'G':{'item':'minecraft:blue_dye'}}
    assert recipe['result']=={'item':'kaleidoscope_tavern:blue_pendant_lamp','count':4}
    grass_recipe=json.loads((root/GRASS_BOARD_RECIPE).read_text())['minecraft:recipe_shapeless']
    grass_ingredients=[{'item':'kaleidoscope_tavern:base_sandwich_board'},{'item':'minecraft:short_grass'}]
    assert grass_recipe['ingredients']==grass_ingredients, 'Short-grass board ingredients differ'
    assert grass_recipe['result']=={'item':'kaleidoscope_tavern:grass_sandwich_board','count':1}, 'Short-grass board result differs'
    assert grass_recipe['unlock']==grass_ingredients+[{'item':'kaleidoscope_tavern:grass_sandwich_board'}], 'Short-grass board unlock differs'
    imported(modules['core/bottle-display-schema.js'], './extension-content.js', {'bottleBase', 'bottleBlock'})
    imported(modules['bedrock/quality-tooltip.js'], '../core/quality-tooltip.js', {'qualityBottleLore', 'isManagedQualityBottleLore', 'isLegacyManagedQualityBottleLore'})
    imported(modules['bedrock/quality-tooltip.js'], '../core/cocktail-tooltip.js', {'normalizeCocktailStack'})
    imported(modules['bedrock/machines.js'], '../core/machines.js', {'interact', 'advanceBarrel'})
    imported(modules['bedrock/machines.js'], '../core/bottle-display-schema.js', {'bottlePermutationBlock', 'bottlePermutationStates'})
    imported(modules['bedrock/decorations.js'], './java-placement-router.js', {'registerJavaBlockUseHandler', 'settleJavaBlockUse'})
    imported(modules['bedrock/decorations.js'], './waterlogging.js', {'setWithWater'})
    imported(modules['data/guide-copy.js'], './guide-native-names.js', {'GUIDE_NATIVE_NAMES', 'guideItemName'})
    imported(modules['data/cookery-guide-payload.js'], './guide-navigation.js', {'extensionGuideCategory'})
    imported(modules['data/cookery-guide-payload.js'], './guide-catalog.js', {'prepareConsolidateGuide'})
    imported(read_module(root, 'runtime/BP/scripts/data/guide-catalog.js', False), './guide-copy.js', {'applyReviewedAddonGuideCopy'})
    imported(read_module(root, 'runtime/BP/scripts/core/bottles.js', False), './extension-content.js', {'externalDrink'})
    imported(read_module(root, 'runtime/BP/scripts/bedrock/bottles.js', False), '../core/bottle-display-schema.js',
             {'bottlePermutationBlock', 'bottlePermutationStates', 'legacyBottleDisplay'})

    languages = {name: parse_lang((root / name).read_text(), name) for name in LOCALE_SOURCES}
    for name in COMPLETE_LOCALE_SOURCES:
        assert QUALITY_UP_KEY in languages[name], ('Missing current quality feedback key', name)
    # Partial Java translations retain the existing English fallback. When an
    # override is present, it must preserve the same placeholder contract.
    for name, labels in languages.items():
        if QUALITY_UP_KEY in labels:
            assert tokens(labels[QUALITY_UP_KEY]) == tokens(languages['runtime/RP/texts/en_US.lang'][QUALITY_UP_KEY]), ('Quality feedback placeholders differ', name)
    localization_result = check_localization(root) if localization else 'not run'

    sources = runtime_sources()
    ledger = json.loads((root / 'data/baseline-reconciliation.json').read_text())
    for section in ('files', 'reviewedFunctionalDeltas'):
        assert not sources & set(ledger.get(section, {})), 'Current extension owner returned to a historical postimage'
    for section in ('reviewedFunctionalDeltaLayers', 'reviewedAssetDeltaLayers'):
        for layer in ledger.get(section, []):
            assert not sources & set(layer['files']), 'Current extension owner returned to a reverse delta'
    reference = json.loads((root / 'data/launch-repair-reference.json').read_text())
    for section in ('reviewedChanges', 'newRuntimeFiles'):
        assert not sources & set(reference[section]), 'Current extension owner returned to the launch hash aggregate'
    pickup = json.loads((root / 'data/pickup-pick-baseline.json').read_text())
    prefixes = json.loads((root / 'data/pick-block-prefixes.json').read_text())
    assert not sources & (set(pickup['files']) | set(prefixes)), 'Current extension owner returned to the pickup hash aggregate'
    return {
        'sources': sorted(sources), 'ownershipAndWiring': 'passed',
        'syntax': 'passed' if syntax else 'not run',
        'localization': localization_result,
        'behavior': 'existing current-extension-contract, transport-integrity, extension-bottle, furniture-interaction, board-farm-interaction, standalone-guide, board-layout, mixology rejection and pickup adapter persistence/destruction and native machine/shaker retention suites; not run by this static check',
        'javaResources': 'existing incense surfaces/sampling, barrel materials/collision and guide checks in the package suite; not run by this static check',
        'bds': False, 'client': False,
    }


if __name__ == '__main__':
    print(json.dumps(check()))
