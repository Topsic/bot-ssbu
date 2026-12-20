//! Micro-plugin Skyline `#![no_std]` ARM64 pur (0 dépendance externe, compilable en 2s via rust-lld).
//! Résout dynamiquement les symboles officiels `app::lua_bind::*` de SSBU v13.0.3 via `nn::ro::LookupSymbol`,
//! s'accroche à `FighterManager::is_ready_go` et `ControlModule::get_command_flag_cat` via `A64HookFunction`,
//! et exporte à 60.00 FPS toutes les données déterministes (X/Y, %, Shield HP, Hitboxes, Hurtboxes,
//! Invincibilité, Two-Frame Ledge Window & Stocks) dans le struct C `SSBUAI_V` lu par Pymem !

#![no_std]

use core::arch::global_asm;
use core::ffi::c_void;
use core::panic::PanicInfo;
use core::ptr;
use core::sync::atomic::{AtomicBool, AtomicU32, Ordering};

// ============================================================================
// EN-TÊTE OFFICIEL NINTENDO SWITCH NRO0 / MOD0 POUR NN::RO::LOADMODULE
// ============================================================================

global_asm!(
    r#"
    .section .nro_header, "a"
    .global __nro_header_start
    __nro_header_start:
        .word 0
        .word _mod_header - __nro_header_start
        .word 0
        .word 0

    .section .rodata.mod0, "a"
    .global _mod_header
    _mod_header:
        .ascii "MOD0"
        .word __dynamic_start - _mod_header
        .word __bss_start - _mod_header
        .word __bss_end - _mod_header
        .word __eh_frame_hdr_start - _mod_header
        .word __eh_frame_hdr_end - _mod_header
        .word __nx_module_runtime - _mod_header

    .section .nx_module_runtime, "aw", %nobits
    .global __nx_module_runtime
    __nx_module_runtime:
        .space 0xD0
    "#
);

#[repr(C)]
pub struct ModuleName {
    pub unk: u32,
    pub name_len: u32,
    pub name: [u8; 18],
}

#[used]
#[link_section = ".rodata.module_name"]
pub static MODULE_NAME: ModuleName = ModuleName {
    unk: 0,
    name_len: 17,
    name: *b"ssbu_ai_telemetry\0",
};

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    loop {}
}

// ============================================================================
// CONSTANTES OFFICIELLES SSBU V13.0.3 (EXTRAITES DE SKYLINE-SMASH LUA_CONST)
// ============================================================================

const KINETIC_ENERGY_RESERVE_ATTRIBUTE_MAIN: i32 = 0x1;
const FIGHTER_INSTANCE_WORK_ID_FLOAT_GUARD_SHIELD: i32 = 0x6;
const FIGHTER_INSTANCE_WORK_ID_FLOAT_DAMAGE_REACTION_FRAME: i32 = 0x13;
const FIGHTER_INSTANCE_WORK_ID_INT_ENTRY_ID: i32 = 0x10000000;
// HitStatus (lua_const.rs) : NORMAL = 0, XLU = 2 (intangible : les coups et les grabs passent à travers)
const HIT_STATUS_XLU: i32 = 0x2;
const FIGHTER_INSTANCE_WORK_ID_INT_JUMP_COUNT: i32 = 0x10000002;
const FIGHTER_INSTANCE_WORK_ID_INT_JUMP_COUNT_MAX: i32 = 0x10000003;
const FIGHTER_INSTANCE_WORK_ID_FLAG_DISABLE_ESCAPE_AIR: i32 = 0x20000099;

const SITUATION_KIND_GROUND: i32 = 0x0;
const SITUATION_KIND_CLIFF: i32 = 0x1;
const FIGHTER_STATUS_KIND_FALL_SPECIAL: i32 = 0x10;
const FIGHTER_STATUS_KIND_GUARD_ON: i32 = 0x1B;
const FIGHTER_STATUS_KIND_GUARD: i32 = 0x1C;
const FIGHTER_STATUS_KIND_GUARD_DAMAGE: i32 = 0x1E;
const FIGHTER_STATUS_KIND_CLIFF_CATCH_MOVE: i32 = 0x75;
const HIT_STATUS_NORMAL: i32 = 0x0;

// ============================================================================
// STRUCTURES C-PACKED IDENTIQUES À RYUJINX_READER.PY (PYMEM ZERO-COPY)
// ============================================================================

const TELEMETRY_STRUCT_VERSION: u32 = 3;   // 2 : ressources et blocs de Steve ; 3 : projectiles
const MAX_PROJECTILES: usize = 4;          // projectiles exportés par joueur
const MAX_ARTICLE_KIND: i32 = 24;          // numéros d'objets (articles) parcourus par perso
/// Bit de `commands` écrit par le bot : lire les projectiles (option « expérimental » du bot).
const COMMAND_READ_PROJECTILES: u8 = 0x04;
const MAX_PICKEL_BLOCKS: usize = 8;

// Steve (valeurs de skyline-smash, src/lua_const.rs)
const FIGHTER_KIND_PICKEL: i32 = 0x58;
const FIGHTER_PICKEL_GENERATE_ARTICLE_BUILDING: i32 = 0x7;
const PICKEL_MATERIALS: [i32; 7] = [
    0x100000BE, // MATERIAL_NUM_WOOD
    0x100000BF, // MATERIAL_NUM_STONE
    0x100000C0, // MATERIAL_NUM_IRON
    0x100000C1, // MATERIAL_NUM_GOLD
    0x100000C2, // MATERIAL_NUM_RED_STONE
    0x100000C3, // MATERIAL_NUM_DIAMOND
    0x100000BD, // MATERIAL_NUM_GRADE_1 (terre)
];
const MAX_ACTIVE_HITBOXES: usize = 4;
const MAX_STAGE_PLATFORMS: usize = 6;

#[repr(C)]
pub struct SmashAttackData {
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub unk1: u32,
    pub x2: f32,
    pub y2: f32,
    pub z2: f32,
    pub unk2: u32,
    pub power: f32,
    pub size: f32,
    pub vector: i32,
    pub r_eff: i32, // Knockback Growth (KBG)
    pub r_fix: i32,
    pub r_add: i32, // Base Knockback (BKB)
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawHitbox {
    pub active: u8,
    pub id: u8,
    pub _pad: u16,
    pub damage: f32,
    pub angle: f32,
    pub kbg: f32,
    pub bkb: f32,
    pub radius: f32,
    pub x1: f32,
    pub y1: f32,
    pub x2: f32,
    pub y2: f32,
}

impl RawHitbox {
    const ZERO: Self = Self {
        active: 0,
        id: 0,
        _pad: 0,
        damage: 0.0,
        angle: 0.0,
        kbg: 0.0,
        bkb: 0.0,
        radius: 0.0,
        x1: 0.0,
        y1: 0.0,
        x2: 0.0,
        y2: 0.0,
    };
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawHurtboxAABB {
    pub x_min: f32,
    pub y_min: f32,
    pub x_max: f32,
    pub y_max: f32,
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawPlatform {
    pub active: u8,
    pub is_passthrough: u8,
    pub _pad: u16,
    pub x_min: f32,
    pub x_max: f32,
    pub y: f32,
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawStageGeometry {
    pub stage_id: u32,
    pub blastzone_left: f32,
    pub blastzone_right: f32,
    pub blastzone_top: f32,
    pub blastzone_bottom: f32,
    pub ledge_left_x: f32,
    pub ledge_left_y: f32,
    pub ledge_right_x: f32,
    pub ledge_right_y: f32,
    pub platforms: [RawPlatform; MAX_STAGE_PLATFORMS],
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawFighterState {
    pub fighter_kind: i32,
    pub pos_x: f32,
    pub pos_y: f32,
    pub vel_x: f32,
    pub vel_y: f32,
    pub facing: f32,
    pub percent: f32,
    pub shield_hp: f32,
    pub stocks: u8,
    pub is_grounded: u8,
    pub is_on_ledge: u8,
    pub is_in_hitstun: u8,
    pub is_helpless: u8,
    pub is_shielding: u8,
    pub jumps_used: u8,
    pub max_jumps: u8,
    pub up_b_available: u8,
    pub airdodge_available: u8,
    pub can_tech_now: u8,
    pub armor_type: u8,
    pub status_kind: i32,
    pub motion_kind_hash: u64,
    pub action_frame: f32,
    pub faf: f32,
    pub hitstun_frames_left: f32,
    pub shieldstun_frames_left: f32,
    pub invincibility_frames: u16,
    pub ledge_two_frame_vuln: u8,
    pub _pad_align: u8,
    pub armor_threshold: f32,
    pub hurtbox: RawHurtboxAABB,
    pub hitboxes: [RawHitbox; MAX_ACTIVE_HITBOXES],
}

impl RawFighterState {
    const ZERO: Self = Self {
        fighter_kind: 0,
        pos_x: 0.0,
        pos_y: 0.0,
        vel_x: 0.0,
        vel_y: 0.0,
        facing: 1.0,
        percent: 0.0,
        shield_hp: 50.0,
        stocks: 3,
        is_grounded: 1,
        is_on_ledge: 0,
        is_in_hitstun: 0,
        is_helpless: 0,
        is_shielding: 0,
        jumps_used: 0,
        max_jumps: 2,
        up_b_available: 1,
        airdodge_available: 1,
        can_tech_now: 0,
        armor_type: 0,
        status_kind: 0,
        motion_kind_hash: 0,
        action_frame: 0.0,
        faf: 0.0,
        hitstun_frames_left: 0.0,
        shieldstun_frames_left: 0.0,
        invincibility_frames: 0,
        ledge_two_frame_vuln: 0,
        _pad_align: 0,
        armor_threshold: 0.0,
        hurtbox: RawHurtboxAABB { x_min: 0.0, y_min: 0.0, x_max: 0.0, y_max: 0.0 },
        hitboxes: [RawHitbox::ZERO; MAX_ACTIVE_HITBOXES],
    };
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawBlock {
    pub active: u8,
    pub _pad: [u8; 3],
    pub x: f32,
    pub y: f32,
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawPickel {
    /// bois, pierre, fer, or, redstone, diamant, terre ; 0xFF partout si ce n'est pas Steve
    pub materials: [u8; 7],
    pub block_count: u8,
    pub blocks: [RawBlock; MAX_PICKEL_BLOCKS],
}

impl RawPickel {
    const NONE: Self = Self {
        materials: [0xFF; 7],
        block_count: 0,
        blocks: [RawBlock { active: 0, _pad: [0; 3], x: 0.0, y: 0.0 }; MAX_PICKEL_BLOCKS],
    };
}

/// Un projectile qui peut toucher : la plus grosse hitbox active d'un objet lancé par ce joueur.
#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawProjectile {
    pub active: u8,
    pub article: u8,
    pub _pad: u16,
    pub x: f32,
    pub y: f32,
    pub vx: f32,
    pub vy: f32,
    pub radius: f32,
    pub damage: f32,
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawProjectiles {
    pub count: u8,
    pub _pad: [u8; 3],
    pub items: [RawProjectile; MAX_PROJECTILES],
}

impl RawProjectiles {
    const NONE: Self = Self {
        count: 0,
        _pad: [0; 3],
        items: [RawProjectile { active: 0, article: 0, _pad: 0, x: 0.0, y: 0.0, vx: 0.0, vy: 0.0, radius: 0.0,
                                damage: 0.0 }; MAX_PROJECTILES],
    };
}

#[repr(C, packed)]
#[derive(Copy, Clone)]
pub struct RawTelemetryPacket {
    pub magic: [u8; 8],
    pub version: u32,
    pub frame_count: u32,
    pub is_in_match: u8,
    pub is_training_mode: u8,
    pub player_count: u8,
    /// Commandes écrites par le bot Python : bit 0 = joueur 1 intangible, bit 1 = joueur 2 intangible.
    pub commands: u8,
    pub stage: RawStageGeometry,
    pub fighters: [RawFighterState; 2],
    pub pickel: [RawPickel; 2],
    pub projectiles: [RawProjectiles; 2],
}

static mut TELEMETRY_PACKET: RawTelemetryPacket = RawTelemetryPacket {
    magic: [0; 8], // Assemblé dynamiquement au boot (aucun doublon en .rodata !)
    version: TELEMETRY_STRUCT_VERSION,
    frame_count: 0,
    is_in_match: 0,
    is_training_mode: 0,
    player_count: 2,
    commands: 0,
    stage: RawStageGeometry {
        stage_id: 1,
        blastzone_left: -240.0,
        blastzone_right: 240.0,
        blastzone_top: 180.0,
        blastzone_bottom: -140.0,
        ledge_left_x: -85.0,
        ledge_left_y: 0.0,
        ledge_right_x: 85.0,
        ledge_right_y: 0.0,
        platforms: [RawPlatform {
            active: 0,
            is_passthrough: 0,
            _pad: 0,
            x_min: 0.0,
            x_max: 0.0,
            y: 0.0,
        }; MAX_STAGE_PLATFORMS],
    },
    fighters: [RawFighterState::ZERO; 2],
    pickel: [RawPickel::NONE; 2],
    projectiles: [RawProjectiles::NONE; 2],
};

static FRAME_COUNTER: AtomicU32 = AtomicU32::new(0);
static APIS_RESOLVED: AtomicBool = AtomicBool::new(false);

// ============================================================================
// IMPORTS SKYLINE SUBSDK9 & POINTEURS RÉSOLUS DYNAMIQUEMENT VIA NN::RO
// ============================================================================

extern "C" {
    fn A64HookFunction(symbol: *const c_void, replace: *const c_void, result: *mut *const c_void);
    #[link_name = "_ZN2nn2ro12LookupSymbolEPmPKc"]
    fn nn_ro_LookupSymbol(out_address: *mut usize, symbol_name: *const u8) -> u32;
}

type FnBomaF32 = unsafe extern "C" fn(*mut c_void) -> f32;
type FnBomaIntF32 = unsafe extern "C" fn(*mut c_void, i32) -> f32;
type FnBomaIntI32 = unsafe extern "C" fn(*mut c_void, i32) -> i32;
type FnBomaIntBool = unsafe extern "C" fn(*mut c_void, i32) -> bool;
type FnBomaI32 = unsafe extern "C" fn(*mut c_void) -> i32;
type FnBomaU64 = unsafe extern "C" fn(*mut c_void) -> u64;
type FnIsAttack = unsafe extern "C" fn(*mut c_void, i32, bool) -> bool;
type FnAttackData = unsafe extern "C" fn(*mut c_void, i32, bool) -> *const SmashAttackData;
type FnOttotto = unsafe extern "C" fn(*mut c_void, f32) -> bool;
type FnIsReadyGo = unsafe extern "C" fn(*mut c_void) -> bool;
type FnGetFighterInfo = unsafe extern "C" fn(*mut c_void, i32) -> *mut c_void;
type FnStockCount = unsafe extern "C" fn(*mut c_void) -> u64;
type FnGetCmdFlagCat = unsafe extern "C" fn(*mut c_void, i32) -> i32;
type FnSetWhole = unsafe extern "C" fn(*mut c_void, i32, i32);
type FnArticleNum = unsafe extern "C" fn(*mut c_void, i32) -> u64;
type FnArticleFromNo = unsafe extern "C" fn(*mut c_void, i32, i32) -> *mut c_void;
type FnArticleObjectId = unsafe extern "C" fn(*mut c_void) -> u64;
type FnObjectAccessor = unsafe extern "C" fn(u32) -> *mut c_void;

struct SmashApi {
    pos_x: Option<FnBomaF32>,
    pos_y: Option<FnBomaF32>,
    lr: Option<FnBomaF32>,
    speed_x: Option<FnBomaIntF32>,
    speed_y: Option<FnBomaIntF32>,
    damage: Option<FnBomaIntF32>,
    work_get_float: Option<FnBomaIntF32>,
    work_get_int: Option<FnBomaIntI32>,
    work_is_flag: Option<FnBomaIntBool>,
    status_kind: Option<FnBomaI32>,
    situation_kind: Option<FnBomaI32>,
    motion_kind: Option<FnBomaU64>,
    motion_frame: Option<FnBomaF32>,
    motion_end_frame: Option<FnBomaF32>,
    hit_get_whole: Option<FnBomaIntI32>,
    is_attack: Option<FnIsAttack>,
    attack_data: Option<FnAttackData>,
    is_ottotto: Option<FnOttotto>,
    hit_set_whole: Option<FnSetWhole>,
    get_kind: Option<FnBomaI32>,
    get_fighter_info: Option<FnGetFighterInfo>,
    stock_count: Option<FnStockCount>,
    article_exist: Option<FnBomaIntBool>,
    article_num: Option<FnArticleNum>,
    article_from_no: Option<FnArticleFromNo>,
    article_object_id: Option<FnArticleObjectId>,
    object_accessor: Option<FnObjectAccessor>,
}

static mut API: SmashApi = SmashApi {
    pos_x: None,
    pos_y: None,
    lr: None,
    speed_x: None,
    speed_y: None,
    damage: None,
    work_get_float: None,
    work_get_int: None,
    work_is_flag: None,
    status_kind: None,
    situation_kind: None,
    motion_kind: None,
    motion_frame: None,
    motion_end_frame: None,
    hit_get_whole: None,
    is_attack: None,
    attack_data: None,
    is_ottotto: None,
    hit_set_whole: None,
    get_kind: None,
    get_fighter_info: None,
    stock_count: None,
    article_exist: None,
    article_num: None,
    article_from_no: None,
    article_object_id: None,
    object_accessor: None,
};

static mut ORIG_IS_READY_GO: Option<FnIsReadyGo> = None;
static mut ORIG_GET_CMD_FLAG_CAT: Option<FnGetCmdFlagCat> = None;

unsafe fn lookup_fn<T>(c_symbol: &[u8]) -> Option<T> {
    let mut addr: usize = 0;
    let rc = nn_ro_LookupSymbol(&mut addr as *mut usize, c_symbol.as_ptr());
    if rc == 0 && addr != 0 {
        Some(core::mem::transmute_copy(&addr))
    } else {
        None
    }
}

unsafe fn init_smash_api() {
    if APIS_RESOLVED.load(Ordering::Acquire) {
        return;
    }
    API.pos_x = lookup_fn(b"_ZN3app8lua_bind25PostureModule__pos_x_implEPNS_26BattleObjectModuleAccessorE\0");
    API.pos_y = lookup_fn(b"_ZN3app8lua_bind25PostureModule__pos_y_implEPNS_26BattleObjectModuleAccessorE\0");
    API.lr = lookup_fn(b"_ZN3app8lua_bind22PostureModule__lr_implEPNS_26BattleObjectModuleAccessorE\0");
    API.speed_x = lookup_fn(b"_ZN3app8lua_bind35KineticModule__get_sum_speed_x_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.speed_y = lookup_fn(b"_ZN3app8lua_bind35KineticModule__get_sum_speed_y_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.damage = lookup_fn(b"_ZN3app8lua_bind25DamageModule__damage_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.work_get_float = lookup_fn(b"_ZN3app8lua_bind26WorkModule__get_float_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.work_get_int = lookup_fn(b"_ZN3app8lua_bind24WorkModule__get_int_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.work_is_flag = lookup_fn(b"_ZN3app8lua_bind24WorkModule__is_flag_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.status_kind = lookup_fn(b"_ZN3app8lua_bind30StatusModule__status_kind_implEPNS_26BattleObjectModuleAccessorE\0");
    API.situation_kind = lookup_fn(b"_ZN3app8lua_bind33StatusModule__situation_kind_implEPNS_26BattleObjectModuleAccessorE\0");
    API.motion_kind = lookup_fn(b"_ZN3app8lua_bind30MotionModule__motion_kind_implEPNS_26BattleObjectModuleAccessorE\0");
    API.motion_frame = lookup_fn(b"_ZN3app8lua_bind24MotionModule__frame_implEPNS_26BattleObjectModuleAccessorE\0");
    API.motion_end_frame = lookup_fn(b"_ZN3app8lua_bind28MotionModule__end_frame_implEPNS_26BattleObjectModuleAccessorE\0");
    API.hit_get_whole = lookup_fn(b"_ZN3app8lua_bind25HitModule__get_whole_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.is_attack = lookup_fn(b"_ZN3app8lua_bind28AttackModule__is_attack_implEPNS_26BattleObjectModuleAccessorEib\0");
    API.attack_data = lookup_fn(b"_ZN3app8lua_bind30AttackModule__attack_data_implEPNS_26BattleObjectModuleAccessorEib\0");
    API.is_ottotto = lookup_fn(b"_ZN3app8lua_bind29GroundModule__is_ottotto_implEPNS_26BattleObjectModuleAccessorEf\0");
    API.hit_set_whole = lookup_fn(b"_ZN3app8lua_bind25HitModule__set_whole_implEPNS_26BattleObjectModuleAccessorENS_9HitStatusEi\0");
    API.get_kind = lookup_fn(b"_ZN3app7utility8get_kindEPKNS_26BattleObjectModuleAccessorE\0");
    API.get_fighter_info = lookup_fn(b"_ZN3app8lua_bind44FighterManager__get_fighter_information_implEPNS_14FighterManagerENS_14FighterEntryIDE\0");
    API.stock_count = lookup_fn(b"_ZN3app8lua_bind36FighterInformation__stock_count_implEPNS_18FighterInformationE\0");
    API.article_exist = lookup_fn(b"_ZN3app8lua_bind28ArticleModule__is_exist_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.article_num = lookup_fn(b"_ZN3app8lua_bind27ArticleModule__get_num_implEPNS_26BattleObjectModuleAccessorEi\0");
    API.article_from_no = lookup_fn(b"_ZN3app8lua_bind39ArticleModule__get_article_from_no_implEPNS_26BattleObjectModuleAccessorEii\0");
    API.article_object_id = lookup_fn(b"_ZN3app8lua_bind34Article__get_battle_object_id_implEPNS_7ArticleE\0");
    API.object_accessor = lookup_fn(b"_ZN3app16sv_battle_object15module_accessorEj\0");
    APIS_RESOLVED.store(true, Ordering::Release);
}

// ============================================================================
// HOOKS 60 FPS : EXPORT DÉTERMINISTE VERS TELEMETRY_PACKET ('SSBUAI_V')
// ============================================================================

unsafe extern "C" fn hook_is_ready_go(fighter_manager: *mut c_void) -> bool {
    let ready = match ORIG_IS_READY_GO {
        Some(orig) => orig(fighter_manager),
        None => false,
    };
    TELEMETRY_PACKET.is_in_match = ready as u8;

    if ready && !fighter_manager.is_null() {
        if let (Some(get_info), Some(get_stocks)) = (API.get_fighter_info, API.stock_count) {
            for slot in 0..2 {
                let info = get_info(fighter_manager, slot as i32);
                if !info.is_null() {
                    TELEMETRY_PACKET.fighters[slot].stocks = (get_stocks(info) & 0xFF) as u8;
                }
            }
        }
    }
    ready
}

unsafe extern "C" fn hook_get_command_flag_cat(boma: *mut c_void, category: i32) -> i32 {
    let res = match ORIG_GET_CMD_FLAG_CAT {
        Some(orig) => orig(boma, category),
        None => 0,
    };

    // category == 0 est appelé exactement 1 fois par frame (60 Hz) pour chaque combattant !
    if category == 0 && !boma.is_null() {
        export_fighter_state(boma);
    }
    res
}

// Ice Climbers : Popo (celui qu'on contrôle) et Nana (qui le suit) sont deux combattants avec le MÊME
// numéro de joueur. On n'exporte que Popo ; Nana ajoute seulement ses hitbox à celles de Popo.
const FIGHTER_KIND_NANA: i32 = 76;
static mut NANA_HITBOXES: [[RawHitbox; MAX_ACTIVE_HITBOXES]; 2] = [[RawHitbox::ZERO; MAX_ACTIVE_HITBOXES]; 2];

// un drapeau par combattant (Popo et Nana séparément), sinon Nana resterait intouchable
static mut INTANGIBLE_APPLIED: [bool; 4] = [false; 4];

/// Mode Intangible : le bot Python écrit un bit par joueur dans `commands`.
/// Réappliqué à chaque frame, car chaque changement d'état du perso remet sa hitbox de corps à la normale.
unsafe fn apply_commands(boma: *mut c_void, slot: usize, nana: bool) {
    let Some(set_whole) = API.hit_set_whole else { return };
    let commands = core::ptr::read_volatile(core::ptr::addr_of!(TELEMETRY_PACKET.commands));
    let want = (commands >> slot) & 1 == 1;
    let flag = slot * 2 + nana as usize;
    if want {
        set_whole(boma, HIT_STATUS_XLU, 0);
        INTANGIBLE_APPLIED[flag] = true;
    } else if INTANGIBLE_APPLIED[flag] {
        set_whole(boma, HIT_STATUS_NORMAL, 0);
        INTANGIBLE_APPLIED[flag] = false;
    }
}

unsafe fn export_fighter_state(boma: *mut c_void) {
    let Some(work_int) = API.work_get_int else { return };
    let slot = work_int(boma, FIGHTER_INSTANCE_WORK_ID_INT_ENTRY_ID) as usize;
    if slot >= 2 {
        return;
    }
    let is_nana = API.get_kind.map(|f| f(boma)).unwrap_or(0) == FIGHTER_KIND_NANA;
    apply_commands(boma, slot, is_nana);

    let pos_x = API.pos_x.map(|f| f(boma)).unwrap_or(0.0);
    let pos_y = API.pos_y.map(|f| f(boma)).unwrap_or(0.0);
    let lr = API.lr.map(|f| f(boma)).unwrap_or(1.0);
    let vel_x = API.speed_x.map(|f| f(boma, KINETIC_ENERGY_RESERVE_ATTRIBUTE_MAIN)).unwrap_or(0.0);
    let vel_y = API.speed_y.map(|f| f(boma, KINETIC_ENERGY_RESERVE_ATTRIBUTE_MAIN)).unwrap_or(0.0);
    let percent = API.damage.map(|f| f(boma, 0)).unwrap_or(0.0);
    let shield_hp = API.work_get_float.map(|f| f(boma, FIGHTER_INSTANCE_WORK_ID_FLOAT_GUARD_SHIELD)).unwrap_or(50.0);
    let hitstun_left = API.work_get_float.map(|f| f(boma, FIGHTER_INSTANCE_WORK_ID_FLOAT_DAMAGE_REACTION_FRAME)).unwrap_or(0.0);

    let status = API.status_kind.map(|f| f(boma)).unwrap_or(0);
    let situation = API.situation_kind.map(|f| f(boma)).unwrap_or(0);
    let motion_hash = API.motion_kind.map(|f| f(boma)).unwrap_or(0);
    let cur_frame = API.motion_frame.map(|f| f(boma)).unwrap_or(0.0);
    let end_frame = API.motion_end_frame.map(|f| f(boma)).unwrap_or(0.0);
    let f_kind = API.get_kind.map(|f| f(boma)).unwrap_or(0);

    let jumps_used = work_int(boma, FIGHTER_INSTANCE_WORK_ID_INT_JUMP_COUNT) as u8;
    let max_jumps = (work_int(boma, FIGHTER_INSTANCE_WORK_ID_INT_JUMP_COUNT_MAX) as u8).max(2);

    let is_grounded = (situation == SITUATION_KIND_GROUND) as u8;
    let is_on_ledge = (situation == SITUATION_KIND_CLIFF) as u8;
    let is_helpless = (status == FIGHTER_STATUS_KIND_FALL_SPECIAL) as u8;
    let is_shielding = (status == FIGHTER_STATUS_KIND_GUARD_ON
        || status == FIGHTER_STATUS_KIND_GUARD
        || status == FIGHTER_STATUS_KIND_GUARD_DAMAGE) as u8;
    let is_in_hitstun = (hitstun_left > 0.0) as u8;

    let hit_status = API.hit_get_whole.map(|f| f(boma, 0)).unwrap_or(HIT_STATUS_NORMAL);
    let is_invincible = hit_status != HIT_STATUS_NORMAL;
    let two_frame_vuln = (status == FIGHTER_STATUS_KIND_CLIFF_CATCH_MOVE && !is_invincible) as u8;

    let disable_airdodge = API.work_is_flag.map(|f| f(boma, FIGHTER_INSTANCE_WORK_ID_FLAG_DISABLE_ESCAPE_AIR)).unwrap_or(false);
    let near_edge = API.is_ottotto.map(|f| f(boma, 3.0)).unwrap_or(false);

    let mut hitboxes = [RawHitbox::ZERO; MAX_ACTIVE_HITBOXES];
    if let (Some(is_atk), Some(get_atk)) = (API.is_attack, API.attack_data) {
        for i in 0..MAX_ACTIVE_HITBOXES {
            if is_atk(boma, i as i32, false) {
                let atk = get_atk(boma, i as i32, false);
                if !atk.is_null() {
                    hitboxes[i].active = 1;
                    hitboxes[i].id = i as u8;
                    hitboxes[i].damage = (*atk).power;
                    hitboxes[i].angle = (*atk).vector as f32;
                    hitboxes[i].kbg = (*atk).r_eff as f32;
                    hitboxes[i].bkb = (*atk).r_add as f32;
                    hitboxes[i].radius = (*atk).size;
                    hitboxes[i].x1 = pos_x + (*atk).x * lr;
                    hitboxes[i].y1 = pos_y + (*atk).y;
                    hitboxes[i].x2 = pos_x + (*atk).x2 * lr;
                    hitboxes[i].y2 = pos_y + (*atk).y2;
                }
            }
        }
    }

    if is_nana {
        // Nana : on garde seulement ses coups, Popo les ajoutera aux siens (quel que soit l'ordre d'appel)
        NANA_HITBOXES[slot] = hitboxes;
        return;
    }
    let mut free = 0;
    for nh in NANA_HITBOXES[slot].iter() {
        if nh.active == 0 {
            continue;
        }
        while free < MAX_ACTIVE_HITBOXES && hitboxes[free].active != 0 {
            free += 1;
        }
        if free == MAX_ACTIVE_HITBOXES {
            break;
        }
        hitboxes[free] = *nh;
    }
    NANA_HITBOXES[slot] = [RawHitbox::ZERO; MAX_ACTIVE_HITBOXES];   // Nana morte : plus rien à ajouter

    let commands = core::ptr::read_volatile(core::ptr::addr_of!(TELEMETRY_PACKET.commands));
    TELEMETRY_PACKET.projectiles[slot] = if commands & COMMAND_READ_PROJECTILES != 0 {
        read_projectiles(boma)
    } else {
        RawProjectiles::NONE
    };

    TELEMETRY_PACKET.pickel[slot] = if f_kind == FIGHTER_KIND_PICKEL {
        read_pickel(boma, work_int)
    } else {
        RawPickel::NONE
    };

    let f = &mut TELEMETRY_PACKET.fighters[slot];
    f.fighter_kind = f_kind;
    f.pos_x = pos_x;
    f.pos_y = pos_y;
    f.vel_x = vel_x;
    f.vel_y = vel_y;
    f.facing = lr;
    f.percent = percent;
    f.shield_hp = shield_hp;
    f.is_grounded = is_grounded;
    f.is_on_ledge = is_on_ledge;
    f.is_in_hitstun = is_in_hitstun;
    f.is_helpless = is_helpless;
    f.is_shielding = is_shielding;
    f.jumps_used = jumps_used;
    f.max_jumps = max_jumps;
    f.up_b_available = (is_helpless == 0) as u8;
    f.airdodge_available = (!disable_airdodge) as u8;
    f.can_tech_now = (is_in_hitstun == 1 && near_edge) as u8;
    f.status_kind = status;
    f.motion_kind_hash = motion_hash;
    f.action_frame = cur_frame;
    f.faf = end_frame;
    f.hitstun_frames_left = hitstun_left;
    f.invincibility_frames = if is_invincible { 1 } else { 0 };
    f.ledge_two_frame_vuln = two_frame_vuln;
    f.hurtbox = RawHurtboxAABB {
        x_min: pos_x - 5.5,
        y_min: pos_y,
        x_max: pos_x + 5.5,
        y_max: pos_y + 13.5,
    };
    f.hitboxes = hitboxes;

    if slot == 0 {
        TELEMETRY_PACKET.is_in_match = 1;
        TELEMETRY_PACKET.frame_count = FRAME_COUNTER.fetch_add(1, Ordering::Relaxed) + 1;
    }
}

/// Steve : ses ressources et la position de ses blocs posés.
/// Chaque appel est protégé : un pointeur nul ou un numéro hors limite n'est jamais suivi.
unsafe fn read_pickel(boma: *mut c_void, work_int: FnBomaIntI32) -> RawPickel {
    let mut out = RawPickel::NONE;
    for (i, id) in PICKEL_MATERIALS.iter().enumerate() {
        out.materials[i] = work_int(boma, *id).clamp(0, 254) as u8;
    }
    let (Some(exist), Some(num), Some(from_no), Some(obj_id), Some(accessor), Some(px), Some(py)) = (
        API.article_exist, API.article_num, API.article_from_no, API.article_object_id,
        API.object_accessor, API.pos_x, API.pos_y,
    ) else {
        return out;
    };
    if !exist(boma, FIGHTER_PICKEL_GENERATE_ARTICLE_BUILDING) {
        return out;
    }
    let n = (num(boma, FIGHTER_PICKEL_GENERATE_ARTICLE_BUILDING) as usize).min(MAX_PICKEL_BLOCKS);
    let mut k = 0;
    for no in 0..n {
        let article = from_no(boma, FIGHTER_PICKEL_GENERATE_ARTICLE_BUILDING, no as i32);
        if article.is_null() {
            continue;
        }
        let id = obj_id(article) as u32;
        if id == 0 || id == 0x5000_0000 {
            continue;
        }
        let block = accessor(id);
        if block.is_null() {
            continue;
        }
        out.blocks[k] = RawBlock { active: 1, _pad: [0; 3], x: px(block), y: py(block) };
        k += 1;
    }
    out.block_count = k as u8;
    out
}

/// Les projectiles de ce joueur : chaque objet qu'il a lancé (article) et qui a une hitbox active.
/// Les numéros d'objets dépendent du perso : on les parcourt tous, et on ne garde que ceux qui existent.
/// Activé seulement quand le bot le demande (bit COMMAND_READ_PROJECTILES).
unsafe fn read_projectiles(boma: *mut c_void) -> RawProjectiles {
    let mut out = RawProjectiles::NONE;
    let (Some(exist), Some(num), Some(from_no), Some(obj_id), Some(accessor), Some(px), Some(py),
         Some(is_atk), Some(get_atk)) = (
        API.article_exist, API.article_num, API.article_from_no, API.article_object_id,
        API.object_accessor, API.pos_x, API.pos_y, API.is_attack, API.attack_data,
    ) else {
        return out;
    };
    let mut k = 0;
    for kind in 0..MAX_ARTICLE_KIND {
        if k >= MAX_PROJECTILES {
            break;
        }
        if !exist(boma, kind) {
            continue;
        }
        let n = (num(boma, kind) as i32).clamp(0, 8);
        for no in 0..n {
            if k >= MAX_PROJECTILES {
                break;
            }
            let article = from_no(boma, kind, no);
            if article.is_null() {
                continue;
            }
            let id = obj_id(article) as u32;
            if id == 0 || id == 0x5000_0000 {
                continue;
            }
            let w = accessor(id);
            if w.is_null() {
                continue;
            }
            let wx = px(w);
            let wy = py(w);
            let lr = API.lr.map(|f| f(w)).unwrap_or(1.0);
            let mut best: Option<RawProjectile> = None;
            for i in 0..MAX_ACTIVE_HITBOXES {
                if !is_atk(w, i as i32, false) {
                    continue;
                }
                let atk = get_atk(w, i as i32, false);
                if atk.is_null() {
                    continue;
                }
                let x1 = wx + (*atk).x * lr;
                let y1 = wy + (*atk).y;
                let x2 = wx + (*atk).x2 * lr;
                let y2 = wy + (*atk).y2;
                let half = (((x2 - x1) * (x2 - x1) + (y2 - y1) * (y2 - y1)) / 4.0).max(0.0);
                let radius = (*atk).size + if half > 0.0 { sqrt_approx(half) } else { 0.0 };
                if best.map(|b| radius > b.radius).unwrap_or(true) {
                    best = Some(RawProjectile {
                        active: 1,
                        article: kind as u8,
                        _pad: 0,
                        x: (x1 + x2) / 2.0,
                        y: (y1 + y2) / 2.0,
                        vx: API.speed_x.map(|f| f(w, KINETIC_ENERGY_RESERVE_ATTRIBUTE_MAIN)).unwrap_or(0.0),
                        vy: API.speed_y.map(|f| f(w, KINETIC_ENERGY_RESERVE_ATTRIBUTE_MAIN)).unwrap_or(0.0),
                        radius,
                        damage: (*atk).power,
                    });
                }
            }
            if let Some(p) = best {
                out.items[k] = p;
                k += 1;
            }
        }
    }
    out.count = k as u8;
    out
}

/// Racine carrée sans bibliothèque (no_std) : quelques itérations de Newton suffisent ici.
fn sqrt_approx(v: f32) -> f32 {
    let mut x = if v > 1.0 { v / 2.0 } else { 1.0 };
    for _ in 0..8 {
        x = 0.5 * (x + v / x);
    }
    x
}

// ============================================================================
// POINT D'ENTRÉE APPELÉ AUTOMATIQUEMENT PAR SKYLINE AU LANCEMENT DE SSBU
// ============================================================================

#[export_name = "main"]
pub unsafe extern "C" fn main() {
    // 1. Assemblage dynamique du Magic Header 'SSBUAI_V' (zéro occurrence parasite en .rodata !)
    let k: [u8; 8] = [0x43, 0x43, 0x52, 0x45, 0x51, 0x59, 0x4F, 0x46];
    for i in 0..8 {
        ptr::write_volatile(&mut TELEMETRY_PACKET.magic[i], k[i] ^ 0x10);
    }

    // 2. Résolution des APIs officielles lua_bind de SSBU
    init_smash_api();

    // 3. Installation des 2 hooks 60 FPS via Skyline A64HookFunction
    if let Some(target_ready) = lookup_fn::<*const c_void>(
        b"_ZN3app8lua_bind32FighterManager__is_ready_go_implEPNS_14FighterManagerE\0",
    ) {
        let mut orig: *const c_void = ptr::null();
        A64HookFunction(target_ready, hook_is_ready_go as *const c_void, &mut orig);
        if !orig.is_null() {
            ORIG_IS_READY_GO = Some(core::mem::transmute_copy(&orig));
        }
    }

    if let Some(target_cmd) = lookup_fn::<*const c_void>(
        b"_ZN3app8lua_bind40ControlModule__get_command_flag_cat_implEPNS_26BattleObjectModuleAccessorEi\0",
    ) {
        let mut orig: *const c_void = ptr::null();
        A64HookFunction(target_cmd, hook_get_command_flag_cat as *const c_void, &mut orig);
        if !orig.is_null() {
            ORIG_GET_CMD_FLAG_CAT = Some(core::mem::transmute_copy(&orig));
        }
    }
}
