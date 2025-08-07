# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
# Final refactored script with full GUI integration.

import gc
import json
import math
import os
import sys
import threading
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
import tkinter as tk

# Ensure pygltflib and simplygon10 are installed
try:
    import pygltflib
    from simplygon10 import Simplygon, simplygon_loader
except ImportError as e:
    print(f"Error: A required library is missing. Please install it. Details: {e}")
    sys.exit(1)

# =============================================================================
# --- 1. PROCESSORS (The "Worker" Functions) ---
# Each function performs a single, specific task on a scene.
# =============================================================================

def process_node_removal_by_name(sg, scene, settings, callbacks):
    """Finds and removes scene nodes by keyword."""
    keywords = settings.get('keywords', [])
    if not keywords:
        return scene

    callbacks['log'](f" -> Removing nodes with keywords: {keywords}")
    nodes_to_delete = []
    upper_keywords = [k.upper() for k in keywords]

    def find_nodes_to_remove(node):
        for i in range(node.GetChildCount()):
            child = node.GetChild(i)
            if not child: continue
            if any(keyword in child.GetName().upper() for keyword in upper_keywords):
                nodes_to_delete.append(child)
            else:
                find_nodes_to_remove(child)

    find_nodes_to_remove(scene.GetRootNode())

    if nodes_to_delete:
        for node in nodes_to_delete:
            parent = node.GetParent()
            if parent: parent.RemoveChild(node)
        callbacks['log'](f" -> Removed {len(nodes_to_delete)} node(s). Tris now: {scene.GetTriangleCount():,}")
    else:
        callbacks['log'](" -> No matching nodes found to remove.")
    return scene

def process_part_removal(sg, scene, settings, callbacks):
    """Removes small parts from the scene based on size."""
    remover_type = settings.get('type', 'none')
    threshold = settings.get('threshold', 0.0)

    if remover_type == 'none':
        return scene

    callbacks['log'](f" -> Performing Part Removal (Type: {remover_type}, Threshold: {threshold})")
    processor = sg.CreateReductionProcessor()
    processor.SetScene(scene)

    remover_settings = processor.GetPartRemoverSettings()
    if remover_type == 'physical':
        remover_settings.SetPartRemoverThresholdType(Simplygon.EPartRemoverThresholdType_PhysicalSize)
    elif remover_type == 'relative':
        remover_settings.SetPartRemoverThresholdType(Simplygon.EPartRemoverThresholdType_PercentageOfSceneDiameter)
    remover_settings.SetThreshold(threshold)

    reduction_settings = processor.GetReductionSettings()
    reduction_settings.SetReductionTargetTriangleRatio(1.0)
    reduction_settings.SetReductionTargets(Simplygon.EStopCondition_All, True, False, False, False)

    processor.RunProcessing()
    callbacks['log'](f" -> Part removal complete. Tris now: {scene.GetTriangleCount():,}")
    return scene

def process_standard_reduction(sg, scene, settings, callbacks):
    """
    Performs reduction using the standard ReductionProcessor, supporting either
    Triangle Ratio or On-Screen Size as the primary target.
    """
    processor = sg.CreateReductionProcessor()
    processor.SetScene(scene)
    rs = processor.GetReductionSettings()
    
    # Get repair settings object
    repair_settings = processor.GetRepairSettings()
    
    # Apply repair settings from GUI if provided
    if 'useWelding' in settings:
        repair_settings.SetUseWelding(settings['useWelding'])
        callbacks['log'](f" -> Welding: {'Enabled' if settings['useWelding'] else 'Disabled'}")
    
    if 'useTJunctionRemover' in settings:
        repair_settings.SetUseTJunctionRemover(settings['useTJunctionRemover'])
        callbacks['log'](f" -> T-Junction Remover: {'Enabled' if settings['useTJunctionRemover'] else 'Disabled'}")
    
    if 'weldDistance' in settings:
        repair_settings.SetWeldDist(settings['weldDistance'])
        callbacks['log'](f" -> Weld Distance: {settings['weldDistance']}")
    
    if 'tjuncDistance' in settings:
        repair_settings.SetTJuncDist(settings['tjuncDistance'])
        callbacks['log'](f" -> T-Junction Distance: {settings['tjuncDistance']}")

    # Common settings
    rs.SetKeepSymmetry(False)
    rs.SetUseAutomaticSymmetryDetection(False)
    rs.SetUseHighQualityNormalCalculation(True)
    rs.SetReductionHeuristics(Simplygon.EReductionHeuristics_Consistent)
    max_deviation = settings.get('maxDeviation', 0.0)
    rs.SetReductionTargetMaxDeviation(max_deviation)
    rs.SetEdgeSetImportance(1.0)
    rs.SetGeometryImportance(1.0)
    
    

    # MODIFICATION: Choose reduction target based on mode
    mode = settings.get('mode', 'triangle_ratio')

    if mode == 'on_screen_size':
        on_screen_size = settings.get('onScreenSize', 300)
        callbacks['log'](f" -> Using ReductionProcessor with On-Screen Size target: {on_screen_size}")
        rs.SetReductionTargetOnScreenSize(on_screen_size)
        # Enable OnScreenSize and MaxDeviation targets
        rs.SetReductionTargets(Simplygon.EStopCondition_All, False, False, True, True)
    else:  # Default to 'triangle_ratio'
        triangle_ratio = settings.get('triangleRatio', 0.5)
        callbacks['log'](f" -> Using ReductionProcessor with Triangle Ratio target: {triangle_ratio}")
        rs.SetReductionTargetTriangleRatio(triangle_ratio)
        # Enable TriangleRatio and MaxDeviation targets
        rs.SetReductionTargets(Simplygon.EStopCondition_All, True, False, True, False)

    # Modular seam settings (applied in both modes)
    seam_settings = processor.GetModularSeamSettings()
    seam_settings.SetModularSeams(settings['modularSeams'])
    seam_settings.SetReductionRatio(settings.get('modularSeamReductionRatio', 0.5))
    seam_settings.SetMaxDeviation(max_deviation)
    seam_settings.SetStopCondition(Simplygon.EStopCondition_All)

    processor.RunProcessing()
    return scene

def process_node_renaming(sg, scene, settings, callbacks):
    """Renames all nodes to conform to the specified LOD level."""
    lod_level = settings.get('lod', 0)
    callbacks['log'](f" -> Renaming nodes with _LOD{lod_level} suffix.")
    new_suffix = f"_LOD{lod_level}"
    count = 0

    def traverse_and_rename(node):
        nonlocal count
        for i in range(node.GetChildCount()):
            traverse_and_rename(node.GetChild(i))

        if node.GetParent(): # Don't rename root
            current_name = node.GetName()
            try:
                lod_index = current_name.upper().rfind("_LOD")
                base_name = current_name[:lod_index] if lod_index != -1 else current_name
                new_name = base_name + new_suffix
                if new_name != current_name:
                    node.SetName(new_name)
                    count += 1
            except Exception: pass

    traverse_and_rename(scene.GetRootNode())
    if count > 0:
        callbacks['log'](f" -> Renamed {count} nodes.")
    return scene

def process_scene_export(sg, scene, settings, callbacks):
    """Exports the scene to a file."""
    output_path = settings.get('output_path')
    callbacks['log'](f" -> Exporting scene to: {output_path}")

    exporter = sg.CreateSceneExporter()
    exporter.SetExportFilePath(output_path)
    exporter.SetScene(scene)
    exporter.Run()
    return scene

def process_glb_tagging(sg, scene, settings, callbacks):
    """Adds a custom 'extras' tag to an exported GLB file."""
    output_path = settings.get('output_path')
    tag_key = settings.get('key', 'tag')
    tag_value = settings.get('value', 'simplygon')

    callbacks['log'](f" -> Attaching tag '{{\"{tag_key}\": \"{tag_value}\"}}' to GLB.")

    try:
        gltf = pygltflib.GLTF2.load(output_path)
        if gltf.scene is not None:
            main_scene = gltf.scenes[gltf.scene]
            if main_scene.extras is None:
                main_scene.extras = {}
            main_scene.extras[tag_key] = tag_value
            gltf.save_binary(output_path)
            callbacks['log'](" -> Tagging successful.")
        else:
            callbacks['log'](" -> WARNING: No main scene in GLB to tag.")
    except Exception as e:
        callbacks['log'](f" -> ERROR: Failed to tag GLB. Reason: {e}")

    return scene

# =============================================================================
# --- 2. PIPELINE CONTROLLER (The "Orchestrator") ---
# This class manages the overall process based on the configuration.
# =============================================================================

class PipelineController:
    def __init__(self, config, callbacks):
        self.config = config
        self.callbacks = callbacks
        self.sg = None

        self.processor_factory = {
            'remove_nodes_by_name': process_node_removal_by_name,
            'part_remover': process_part_removal,
            'standard_reduction': process_standard_reduction,
            'rename_nodes': process_node_renaming,
            'export': process_scene_export,
            'tag_glb': process_glb_tagging,
        }

    def log(self, message):
        self.callbacks['log'](message)

    def run(self):
        try:
            self._initialize_simplygon()
            self.log(f"Loading base scene (LOD0) from: {self.config['scene_path']}")
            base_scene = self._load_scene(self.config['scene_path'])
            sgModularSeams = self._manage_modular_seams(base_scene)
            if self.config.get('debug_seams'):
                self._debug_seams(sgModularSeams)

            lod_levels = sorted(self.config['lods'].keys())
            total_lods = len(lod_levels)
            cascaded_scene = base_scene

            for i, lod_level in enumerate(lod_levels):
                self.log(f"\n{'='*15} PROCESSING LOD {lod_level} ({i+1}/{total_lods}) {'='*15}")
                self.callbacks['update_progress'](i / total_lods, f"Processing LOD {lod_level}...")

                scene_to_process = cascaded_scene.NewCopy()
                self.log(f" -> Input scene has {scene_to_process.GetTriangleCount():,} triangles.")

                cascaded_scene = self._run_lod_pipeline(lod_level, scene_to_process, sgModularSeams)

                self.callbacks['update_lod_result'](lod_level, cascaded_scene.GetTriangleCount())
                self._check_log()

            self.log(f"\n{'='*15} All LOD generation processes complete {'='*15}")
            self.callbacks['processing_finished'](success=True)

        except Exception as e:
            error_message = f"\nAN ERROR OCCURRED: {e}"
            self.log(error_message)
            self.log(traceback.format_exc())
            self.callbacks['show_error']("Processing Error", error_message)
            self.callbacks['processing_finished'](success=False)
        finally:
            self._shutdown_simplygon()

    def _run_lod_pipeline(self, lod_level, scene, sgModularSeams):
        lod_config = self.config['lods'][lod_level]
        lod_pipeline = lod_config.get('pipeline', [])

        processed_scene = scene
        for step in lod_pipeline:
            step_type = step.get('type')
            processor_func = self.processor_factory.get(step_type)

            if processor_func:
                step_settings = step.get('settings', {})
                step_settings['lod'] = lod_level
                step_settings['modularSeams'] = sgModularSeams

                if step_type in ['export', 'tag_glb']:
                     output_dir = os.path.join(self.config['output_dir'], f"LOD_{lod_level}")
                     os.makedirs(output_dir, exist_ok=True)
                     step_settings['output_path'] = os.path.join(output_dir, f'LOD_{lod_level}_Scene.glb')

                processed_scene = processor_func(self.sg, processed_scene, step_settings, self.callbacks)
            else:
                self.log(f" -> WARNING: Unknown processor type '{step_type}' in LOD {lod_level} pipeline.")

        return processed_scene

    def _initialize_simplygon(self):
        self.log("Initializing Simplygon...")
        self.sg = simplygon_loader.init_simplygon()
        if self.sg is None: raise Exception(Simplygon.GetLastInitializationError())
        self.log("Simplygon Initialized successfully.")

    def _shutdown_simplygon(self):
        if self.sg:
            self.sg = None
            gc.collect()
            self.log("\nScript finished.")

    def _load_scene(self, filepath):
        importer = self.sg.CreateSceneImporter()
        importer.SetImportFilePath(filepath)
        if Simplygon.Failed(importer.Run()): raise Exception(f'Failed to load scene: {filepath}')
        return importer.GetScene()

    def _manage_modular_seams(self, scene):
        seam_config = self.config['seams']
        if seam_config['mode'] == 'generate':
            self.log("Generating new modular seams...")
            analyzer = self.sg.CreateModularSeamAnalyzer()
            analyzer.SetTolerance(scene.GetRadius() * 0.0001)
            analyzer.SetIsTranslationIndependent( False )
            geom_ids = scene.SelectNodes("ISceneMesh")
            selection_set = scene.GetSelectionSetTable().GetSelectionSet(geom_ids)
            for i in range(selection_set.GetItemCount()):
                guid = selection_set.GetItem(i)
                mesh = Simplygon.spSceneMesh.SafeCast(scene.GetNodeByGUID(guid))
                analyzer.AddGeometry(mesh.GetGeometry())
            analyzer.Analyze(self.sg.CreateReductionSettings())
            seams = analyzer.GetModularSeams()
            if seam_config.get('save_path'):
                self.log(f"Saving seams to: {seam_config['save_path']}")
                seams.SaveToFile(seam_config['save_path'])
            return seams
        elif seam_config['mode'] == 'load':
            self.log(f"Loading seams from: {seam_config['load_path']}")
            seams = self.sg.CreateModularSeams()
            seams.LoadFromFile(seam_config['load_path'])
            return seams
        return None

    def _debug_seams(self, seams):
        self.log("Exporting seam debug geometries...")
        output_dir = os.path.join(self.config['output_dir'], "Seam_Debug_Files")
        os.makedirs(output_dir, exist_ok=True)
        for i in range(seams.GetModularSeamCount()):
            debug_geom = seams.NewDebugModularSeamGeometry(i)
            debug_scene = self.sg.CreateScene()
            debug_scene.GetRootNode().CreateChildMesh(debug_geom)
            exporter = self.sg.CreateSceneExporter()
            exporter.SetExportFilePath(os.path.join(output_dir, f'seam_{i}.obj'))
            exporter.SetScene(debug_scene)
            exporter.Run()
        self.log("Seam debug export complete.")

    def _check_log(self):
        if self.sg.ErrorOccurred():
            errors = self.sg.CreateStringArray()
            self.sg.GetErrorMessages(errors)
            for i in range(errors.GetItemCount()): self.log(f"ERROR: {errors.GetItem(i)}")
            self.sg.ClearErrorMessages()
        if self.sg.WarningOccurred():
            warnings = self.sg.CreateStringArray()
            self.sg.GetWarningMessages(warnings)
            for i in range(warnings.GetItemCount()): self.log(f"WARNING: {warnings.GetItem(i)}")
            self.sg.ClearWarningMessages()

# =============================================================================
# --- 3. GUI (The "User Interface") ---
# This class handles all UI elements and builds the configuration.
# =============================================================================

class Tooltip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tooltip_window = None
        self.widget.bind("<Enter>", self.show_tooltip)
        self.widget.bind("<Leave>", self.hide_tooltip)

    def show_tooltip(self, event):
        if self.tooltip_window or not self.text: return
        x, y, _, _ = self.widget.bbox("insert")
        x += self.widget.winfo_rootx() + 25
        y += self.widget.winfo_rooty() + 25
        self.tooltip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        label = tk.Label(tw, text=self.text, justify=tk.LEFT, background="#2C2C2C", foreground="#FAFAFA", relief=tk.SOLID, borderwidth=1, font=("TkDefaultFont", 9, "normal"), wraplength=300, padx=5, pady=5)
        label.pack(ipadx=1)

    def hide_tooltip(self, event):
        if self.tooltip_window:
            self.tooltip_window.destroy()
        self.tooltip_window = None

class Application(tk.Frame):
    def __init__(self, master=None):
        super().__init__(master)
        self.master = master
        self.master.title("Simplygon Tool")
        self.master.geometry("850x850")

        self.BG_COLOR = "#2E2E2E"
        self.FG_COLOR = "#BEBEBE"
        self.FRAME_COLOR = "#3A3A3A"
        self.BORDER_COLOR = "#4F4F4F"
        self.ACCENT_COLOR = "#546E7A"
        self.ENTRY_BG = "#424242"
        self.BUTTON_COLOR = "#4A4A4A"
        self.BUTTON_ACTIVE = "#5A5A5A"

        self.master.config(bg=self.BG_COLOR)
        self.config(bg=self.BG_COLOR)

        self.lod_setting_entries = {}
        self.lod_result_labels = {}
        self.setup_styles()
        self.create_widgets()

    def setup_styles(self):
        style = ttk.Style(self.master)
        style.theme_use('clam')
        style.configure('.', background=self.BG_COLOR, foreground=self.FG_COLOR, fieldbackground=self.ENTRY_BG, borderwidth=0, focuscolor=self.ACCENT_COLOR)
        style.map('.', background=[('disabled', self.BG_COLOR), ('active', self.BG_COLOR)], foreground=[('disabled', '#777777')])
        style.configure('TFrame', background=self.BG_COLOR)
        style.configure('TLabelFrame', background=self.FRAME_COLOR, bordercolor=self.BORDER_COLOR, borderwidth=1)
        style.configure('TLabelFrame.Label', background=self.FRAME_COLOR, foreground=self.ACCENT_COLOR, font=('TkDefaultFont', 10, 'bold'))
        style.configure('TButton', background=self.BUTTON_COLOR, foreground=self.FG_COLOR, font=('TkDefaultFont', 9, 'bold'), borderwidth=1, relief='raised', padding=6)
        style.map('TButton', background=[('active', self.BUTTON_ACTIVE), ('pressed', self.BUTTON_ACTIVE)], relief=[('pressed', 'sunken')])
        style.configure('Run.TButton', background=self.ACCENT_COLOR, foreground="white", font=('TkDefaultFont', 11, 'bold'))
        style.map('Run.TButton', background=[('active', '#607D8B'), ('pressed', '#607D8B')])
        style.configure('TEntry', borderwidth=1, relief='flat', fieldbackground=self.ENTRY_BG)
        style.map('TEntry', fieldbackground=[('disabled', self.FRAME_COLOR)])
        style.configure('TSpinbox', borderwidth=1, relief='flat', fieldbackground=self.ENTRY_BG)
        style.configure('TRadiobutton', indicatorbackground=self.ENTRY_BG, indicatormargin=5, indicatordiameter=15)
        style.map('TRadiobutton', indicatorbackground=[('selected', self.ACCENT_COLOR), ('active', self.BUTTON_ACTIVE)])
        style.configure('TCheckbutton', indicatorbackground=self.ENTRY_BG, indicatormargin=5, indicatordiameter=15)
        style.map('TCheckbutton', indicatorbackground=[('selected', self.ACCENT_COLOR), ('active', self.BUTTON_ACTIVE)])
        style.configure('Horizontal.TProgressbar', troughcolor=self.FRAME_COLOR, background=self.ACCENT_COLOR, thickness=4, borderwidth=0)
        style.configure('TCombobox', borderwidth=1, relief='flat', fieldbackground=self.ENTRY_BG, arrowcolor=self.FG_COLOR)
        style.map('TCombobox', fieldbackground=[('readonly', self.ENTRY_BG)])

    def create_widgets(self):
        self.pack(fill="both", expand=True, padx=10, pady=10)

        settings_frame = ttk.Frame(self, style='TFrame')
        settings_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
        log_frame = ttk.Frame(self, style='TFrame', padding=(0, 15, 0, 15))
        log_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        control_frame = ttk.Frame(self, style='TFrame')
        control_frame.pack(side=tk.BOTTOM, fill=tk.X, expand=False, pady=(10,0))

        io_frame = ttk.LabelFrame(settings_frame, text="INPUT & OUTPUT", padding=10)
        io_frame.pack(fill=tk.X, expand=True, pady=(0, 5))
        io_frame.columnconfigure(1, weight=1)
        self.scene_path = tk.StringVar()
        ttk.Label(io_frame, text="Scene File").grid(row=0, column=0, sticky="w", pady=2, padx=(0,10))
        ttk.Entry(io_frame, textvariable=self.scene_path).grid(row=0, column=1, sticky="ew")
        ttk.Button(io_frame, text="Browse", command=self.browse_scene).grid(row=0, column=2, padx=(5,0))
        self.output_dir = tk.StringVar()
        ttk.Label(io_frame, text="Output Dir").grid(row=1, column=0, sticky="w", pady=2, padx=(0,10))
        ttk.Entry(io_frame, textvariable=self.output_dir).grid(row=1, column=1, sticky="ew")
        ttk.Button(io_frame, text="Browse", command=self.browse_output).grid(row=1, column=2, padx=(5,0))

        config_frame = ttk.Frame(settings_frame)
        config_frame.pack(fill=tk.X, expand=True, pady=(5,5))
        config_frame.columnconfigure(0, weight=1)
        config_frame.columnconfigure(1, weight=1)

        seam_frame = ttk.LabelFrame(config_frame, text="MODULAR SEAMS", padding=10)
        seam_frame.grid(row=0, column=0, sticky="nsew", padx=(0,5))
        seam_frame.columnconfigure(1, weight=1)
        self.seam_mode = tk.StringVar(value="generate")
        ttk.Radiobutton(seam_frame, text="Generate New", variable=self.seam_mode, value="generate", command=self.toggle_seam_widgets).grid(row=0, column=0, columnspan=3, sticky="w")
        self.seam_save_path = tk.StringVar()
        self.seam_save_entry = ttk.Entry(seam_frame, textvariable=self.seam_save_path, width=15)
        self.seam_save_entry.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(20,2), pady=2)
        self.seam_save_button = ttk.Button(seam_frame, text="Save As", command=self.browse_save_seams)
        self.seam_save_button.grid(row=1, column=2, sticky="ew")
        ttk.Radiobutton(seam_frame, text="Load Existing", variable=self.seam_mode, value="load", command=self.toggle_seam_widgets).grid(row=2, column=0, columnspan=3, sticky="w", pady=(5,0))
        self.seam_load_path = tk.StringVar()
        self.seam_load_entry = ttk.Entry(seam_frame, textvariable=self.seam_load_path, state="disabled", width=15)
        self.seam_load_entry.grid(row=3, column=0, columnspan=2, sticky="ew", padx=(20,2), pady=2)
        self.seam_load_button = ttk.Button(seam_frame, text="Browse", command=self.browse_load_seams, state="disabled")
        self.seam_load_button.grid(row=3, column=2, sticky="ew")
        self.debug_seams = tk.BooleanVar(value=False)
        ttk.Checkbutton(seam_frame, text="Export Seam Debug Geometry", variable=self.debug_seams).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8,0))

        adv_frame = ttk.LabelFrame(config_frame, text="ADVANCED", padding=10)
        adv_frame.grid(row=0, column=1, sticky="nsew", padx=(5,0))
        adv_frame.columnconfigure(1, weight=1)
        ttk.Label(adv_frame, text="Part Remover (LOD 3+):", font=('TkDefaultFont', 9, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0,5))
        self.part_remover_mode = tk.StringVar(value="none")
        self.physical_threshold = tk.StringVar(value="0.5")
        self.relative_threshold = tk.StringVar(value="0.05")
        ttk.Radiobutton(adv_frame, text="None", variable=self.part_remover_mode, value="none", command=self.toggle_remover_entries).grid(row=1, column=0, columnspan=2, sticky='w')
        physical_rb = ttk.Radiobutton(adv_frame, text="Physical Size", variable=self.part_remover_mode, value="physical", command=self.toggle_remover_entries)
        physical_rb.grid(row=2, column=0, sticky='w', padx=(10,5))
        Tooltip(physical_rb, "Removes parts smaller than a fixed size in world units.")
        self.physical_entry = ttk.Entry(adv_frame, textvariable=self.physical_threshold, width=10)
        self.physical_entry.grid(row=2, column=1, sticky='ew')
        relative_rb = ttk.Radiobutton(adv_frame, text="Relative Size", variable=self.part_remover_mode, value="relative", command=self.toggle_remover_entries)
        relative_rb.grid(row=3, column=0, sticky='w', padx=(10,5))
        Tooltip(relative_rb, "Removes parts smaller than a percentage of the scene's diameter.")
        self.relative_entry = ttk.Entry(adv_frame, textvariable=self.relative_threshold, width=10)
        self.relative_entry.grid(row=3, column=1, sticky='ew')

        self.lod_frame = ttk.LabelFrame(settings_frame, text="LOD LEVELS", padding=10)
        self.lod_frame.pack(fill=tk.X, expand=True, pady=(5, 5))
        for i in range(1, 6): self.lod_frame.columnconfigure(i, weight=1)
        lod_count_frame = ttk.Frame(self.lod_frame)
        lod_count_frame.grid(row=0, column=0, columnspan=6, sticky='w', pady=(0, 10))
        ttk.Label(lod_count_frame, text="Number of LODs:").pack(side=tk.LEFT, anchor="w")
        self.num_lods_spinbox = ttk.Spinbox(lod_count_frame, from_=1, to=10, width=5, command=self.create_lod_entries)
        self.num_lods_spinbox.pack(side=tk.LEFT, anchor="w", padx=5)
        self.num_lods_spinbox.set(4)
        ttk.Button(lod_count_frame, text="Apply 50% Preset", command=self.apply_50_percent_preset).pack(side=tk.LEFT, padx=(20, 0))
        ttk.Button(lod_count_frame, text="Save Preset", command=self.save_lod_preset).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Button(lod_count_frame, text="Load Preset", command=self.load_lod_preset).pack(side=tk.LEFT, padx=(5, 0))
        self.create_lod_entries()

        ttk.Label(log_frame, text="LOG OUTPUT", style="TLabelFrame.Label").pack(anchor="w")
        self.log_text = scrolledtext.ScrolledText(log_frame, wrap=tk.WORD, state='disabled', height=10, bg=self.FRAME_COLOR, fg=self.FG_COLOR, relief='flat', borderwidth=0, font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True, pady=(2,5))

        self.progress_label = ttk.Label(control_frame, text="Idle", anchor=tk.CENTER)
        self.progress_label.pack(fill='x', expand=True)
        self.progress = ttk.Progressbar(control_frame, orient="horizontal", length=100, mode="determinate")
        self.progress.pack(fill="x", expand=False, pady=(2,8))
        self.run_button = ttk.Button(control_frame, text="Run Processing", command=self.start_processing, style="Run.TButton")
        self.run_button.pack(pady=(5,0), fill='x')

        self.toggle_seam_widgets()
        self.toggle_remover_entries()
        
        # Add this in the create_widgets method, after the part remover section
        # Repair Settings Frame
        repair_frame = ttk.LabelFrame(adv_frame, text="Repair Settings", padding=5)
        repair_frame.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(5,0))

        # Use Welding checkbox
        self.use_welding = tk.BooleanVar(value=True)
        welding_cb = ttk.Checkbutton(repair_frame, text="Use Welding", variable=self.use_welding)
        welding_cb.grid(row=0, column=0, sticky='w', padx=(0, 20))
        Tooltip(welding_cb, "Enable vertex welding to merge vertices within welding distance")

        # Use T-Junction Remover checkbox
        self.use_tjunction = tk.BooleanVar(value=True)
        tjunction_cb = ttk.Checkbutton(repair_frame, text="Use T-Junction Remover", variable=self.use_tjunction)
        tjunction_cb.grid(row=0, column=1, sticky='w')
        Tooltip(tjunction_cb, "Remove T-junctions by splitting edges and merging vertices")

        # Welding Distance
        ttk.Label(repair_frame, text="Weld Distance:").grid(row=1, column=0, sticky='w', pady=(5, 0))
        self.weld_distance = tk.StringVar(value="0.0")
        weld_entry = ttk.Entry(repair_frame, textvariable=self.weld_distance, width=10)
        weld_entry.grid(row=1, column=1, sticky='w', pady=(5, 0))
        Tooltip(weld_entry, "Distance below which vertices will be welded (0.0 = automatic)")

        # T-Junction Distance
        ttk.Label(repair_frame, text="T-Junc Distance:").grid(row=2, column=0, sticky='w', pady=(5, 0))
        self.tjunc_distance = tk.StringVar(value="0.0")
        tjunc_entry = ttk.Entry(repair_frame, textvariable=self.tjunc_distance, width=10)
        tjunc_entry.grid(row=2, column=1, sticky='w', pady=(5, 0))
        Tooltip(tjunc_entry, "Distance below which T-junctions will be fixed (0.0 = automatic)")

    def apply_50_percent_preset(self):
        current_ratio = 1.0
        for level in sorted(self.lod_setting_entries.keys()):
            lod_data = self.lod_setting_entries[level]
            # Set mode to Triangle Ratio for this preset
            lod_data['mode_var'].set("Triangle Ratio")
            self._update_lod_row_ui(level) # Update UI to show correct fields
            
            # Apply 50% reduction
            current_ratio *= 0.5
            formatted_ratio = f"{current_ratio:.4f}".rstrip('0').rstrip('.')
            
            # Set triangle ratio values
            lod_data['string_vars']['triangleRatio'].set(formatted_ratio)
            lod_data['string_vars']['modularSeamReductionRatio'].set(formatted_ratio)
            lod_data['string_vars']['maxDeviation'].set("0.0")

    def toggle_remover_entries(self):
        mode = self.part_remover_mode.get()
        self.physical_entry.config(state='normal' if mode == 'physical' else 'disabled')
        self.relative_entry.config(state='normal' if mode == 'relative' else 'disabled')

    def toggle_seam_widgets(self):
        mode = self.seam_mode.get()
        is_generate = (mode == 'generate')
        self.seam_save_entry.config(state="normal" if is_generate else "disabled")
        self.seam_save_button.config(state="normal" if is_generate else "disabled")
        self.seam_load_entry.config(state="disabled" if is_generate else "normal")
        self.seam_load_button.config(state="disabled" if is_generate else "normal")

    def _update_lod_row_ui(self, lod_level):
        """Shows/hides entry widgets based on the selected mode for an LOD row."""
        if lod_level not in self.lod_setting_entries: return
        
        lod_data = self.lod_setting_entries[lod_level]
        mode = lod_data['mode_var'].get()
        widgets = lod_data['widgets']

        is_ratio_mode = mode == "Triangle Ratio"
        
        # Toggle widgets
        widgets['triangle_ratio'].grid() if is_ratio_mode else widgets['triangle_ratio'].grid_remove()
        widgets['on_screen_size'].grid() if not is_ratio_mode else widgets['on_screen_size'].grid_remove()
        
        # Update header labels
        self._update_lod_headers(mode)

    def _update_lod_headers(self, mode):
        """Updates the column headers in the LOD frame."""
        # Clear existing header in the dynamic column
        for w in self.lod_frame.winfo_children():
            if w.grid_info().get('row') == 1 and w.grid_info().get('column') == 2:
                w.destroy()

        if mode == "Triangle Ratio":
            header_text = "Triangle Ratio"
            tooltip_text = "Target triangle ratio for the reduction (e.g., 0.5 for 50%)."
        else: # On Screen Size
            header_text = "On Screen Size"
            tooltip_text = "Target on-screen size in pixels."
        
        lbl = ttk.Label(self.lod_frame, text=header_text, font=('TkDefaultFont', 9, 'bold'))
        lbl.grid(row=1, column=2, padx=5, pady=(5,2), sticky='ew')
        Tooltip(lbl, tooltip_text)

    def create_lod_entries(self):
        # Clear old widgets
        for widget in self.lod_frame.winfo_children():
            if widget.grid_info().get('row', 0) > 0: widget.destroy()

        self.lod_setting_entries.clear()
        self.lod_result_labels.clear()
        
        try: num_lods = int(self.num_lods_spinbox.get())
        except (ValueError, tk.TclError): num_lods = 1

        # Create base headers
        headers = ["LOD", "Mode", "", "Seam Ratio", "Max Deviation", "Result Polys"]
        tooltips = {
            "Seam Ratio": "Reduction ratio specifically for the 'seam' area between modules.",
            "Max Deviation": "Maximum allowed surface deviation from the original."
        }
        for col, text in enumerate(headers):
            lbl = ttk.Label(self.lod_frame, text=text, font=('TkDefaultFont', 9, 'bold'))
            lbl.grid(row=1, column=col, padx=5, pady=(5,2), sticky='ew')
            if text in tooltips: Tooltip(lbl, tooltips[text])

        for i in range(1, num_lods + 1):
            row = i + 1
            ttk.Label(self.lod_frame, text=f"LOD {i}").grid(row=row, column=0, sticky="w", padx=(5,10))

            # --- Mode Selection ---
            mode_var = tk.StringVar(value="Triangle Ratio")
            mode_combo = ttk.Combobox(self.lod_frame, textvariable=mode_var, values=["Triangle Ratio", "On Screen Size"], state="readonly", width=14)
            mode_combo.grid(row=row, column=1, padx=5, pady=2, sticky='ew')
            mode_combo.bind("<<ComboboxSelected>>", lambda event, level=i: self._update_lod_row_ui(level))

            # --- Entry Variables ---
            string_vars = {
                'triangleRatio': tk.StringVar(value="0.5"),
                'onScreenSize': tk.StringVar(value="300"),
                'modularSeamReductionRatio': tk.StringVar(value="0.5"),
                'maxDeviation': tk.StringVar(value="0.0"),
            }

            # --- Entry Widgets ---
            tri_ratio_entry = ttk.Entry(self.lod_frame, textvariable=string_vars['triangleRatio'], width=15)
            screen_size_entry = ttk.Entry(self.lod_frame, textvariable=string_vars['onScreenSize'], width=15)
            seam_ratio_entry = ttk.Entry(self.lod_frame, textvariable=string_vars['modularSeamReductionRatio'], width=15)
            max_dev_entry = ttk.Entry(self.lod_frame, textvariable=string_vars['maxDeviation'], width=15)

            # --- Place widgets in grid ---
            tri_ratio_entry.grid(row=row, column=2, padx=5, pady=2, sticky='ew')
            screen_size_entry.grid(row=row, column=2, padx=5, pady=2, sticky='ew')
            seam_ratio_entry.grid(row=row, column=3, padx=5, pady=2, sticky='ew')
            max_dev_entry.grid(row=row, column=4, padx=5, pady=2, sticky='ew')

            # --- Store all data ---
            self.lod_setting_entries[i] = {
                'mode_var': mode_var,
                'string_vars': string_vars,
                'widgets': {
                    'triangle_ratio': tri_ratio_entry,
                    'on_screen_size': screen_size_entry,
                }
            }

            # --- Result Label ---
            result_label = ttk.Label(self.lod_frame, text="-")
            result_label.grid(row=row, column=5, padx=5, pady=2)
            self.lod_result_labels[i] = result_label

            # --- Set initial UI state ---
            self._update_lod_row_ui(i)
        
        # Set headers for the default mode
        if num_lods > 0:
            self._update_lod_headers("Triangle Ratio")

    def browse_scene(self):
        if path := filedialog.askopenfilename(title="Select Scene File (LOD0)", filetypes=(("3D Scene Files", "*.obj *.fbx *.glb"), ("All files", "*.*"))):
            self.scene_path.set(path)

    def browse_output(self):
        if path := filedialog.askdirectory(title="Select Main Directory for LODs"):
            self.output_dir.set(path)

    def browse_save_seams(self):
        if path := filedialog.asksaveasfilename(title="Save Modular Seam File", defaultextension=".modseam", filetypes=(("Modular Seam Files", "*.modseam"), ("All files", "*.*"))):
            self.seam_save_path.set(path)

    def browse_load_seams(self):
        if path := filedialog.askopenfilename(title="Select Modular Seam File", filetypes=(("Modular Seam Files", "*.modseam"), ("All files", "*.*"))):
            self.seam_load_path.set(path)

    def save_lod_preset(self):
        try:
            settings = {}
            for level, data in self.lod_setting_entries.items():
                settings[str(level)] = {
                    'mode': data['mode_var'].get(),
                    'values': {key: var.get() for key, var in data['string_vars'].items()}
                }

            preset_data = {'num_lods': int(self.num_lods_spinbox.get()), 'lod_settings': settings}
            preset_data['repair_settings'] = {
            'use_welding': self.use_welding.get(),
            'use_tjunction': self.use_tjunction.get(),
            'weld_distance': self.weld_distance.get(),
            'tjunc_distance': self.tjunc_distance.get()
            }
            if file_path := filedialog.asksaveasfilename(title="Save LOD Preset", defaultextension=".json", filetypes=(("JSON Files", "*.json"),)):
                with open(file_path, 'w') as f: json.dump(preset_data, f, indent=4)
                messagebox.showinfo("Save Preset", "LOD preset saved successfully!")
        except Exception as e:
            messagebox.showerror("Save Preset Error", f"Failed to save preset: {e}")

    def load_lod_preset(self):
        if not (file_path := filedialog.askopenfilename(title="Load LOD Preset", filetypes=(("JSON Files", "*.json"),))): return
        try:
            with open(file_path, 'r') as f: preset_data = json.load(f)
            
            self.num_lods_spinbox.set(preset_data.get('num_lods', 1))
            self.create_lod_entries() # Rebuild UI first

            for level_str, settings in preset_data.get('lod_settings', {}).items():
                level = int(level_str)
                if level in self.lod_setting_entries:
                    lod_data = self.lod_setting_entries[level]
                    
                    # Set mode and update UI to show correct fields
                    mode_type = settings.get('mode', 'Triangle Ratio')
                    lod_data['mode_var'].set(mode_type)
                    self._update_lod_row_ui(level)

                    # Set values for all string vars
                    for key, value in settings.get('values', {}).items():
                        if key in lod_data['string_vars']:
                            lod_data['string_vars'][key].set(value)
            if 'repair_settings' in preset_data:
                self.use_welding.set(preset_data['repair_settings'].get('use_welding', True))
                self.use_tjunction.set(preset_data['repair_settings'].get('use_tjunction', True))
                self.weld_distance.set(preset_data['repair_settings'].get('weld_distance', '0.0'))
                self.tjunc_distance.set(preset_data['repair_settings'].get('tjunc_distance', '0.0'))
                            
            messagebox.showinfo("Load Preset", "LOD preset loaded successfully!")
        except Exception as e:
            messagebox.showerror("Load Preset Error", f"An unexpected error occurred: {e}")

    def build_config_from_ui(self):
        """Gathers all settings from the UI into a structured dictionary."""
        if not self.scene_path.get() or not self.output_dir.get():
            raise ValueError("Scene File and Output Directory must be specified.")

        config = {
            'scene_path': self.scene_path.get(),
            'output_dir': self.output_dir.get(),
            'debug_seams': self.debug_seams.get(),
            'seams': { 'mode': self.seam_mode.get(), 'save_path': self.seam_save_path.get(), 'load_path': self.seam_load_path.get() },
            'lods': {}
        }

        for level, data in self.lod_setting_entries.items():
            pipeline = []

            # Add pre-reduction steps
            if level >= 2: pipeline.append({'type': 'remove_nodes_by_name', 'settings': {'keywords': ['INT', 'Decal']}})

            remover_mode = self.part_remover_mode.get()
            if level >= 3 and remover_mode != 'none':
                threshold = float(self.physical_threshold.get() if remover_mode == 'physical' else self.relative_threshold.get())
                pipeline.append({'type': 'part_remover', 'settings': {'type': remover_mode, 'threshold': threshold}})

            # Add the standard reduction step with selected mode
            mode_str = data['mode_var'].get()
            string_vars = data['string_vars']
            
            settings = {
                'modularSeamReductionRatio': float(string_vars['modularSeamReductionRatio'].get()),
                'maxDeviation': float(string_vars['maxDeviation'].get()),
                # Add repair settings
                'useWelding': self.use_welding.get(),
                'useTJunctionRemover': self.use_tjunction.get(),
                'weldDistance': float(self.weld_distance.get()),
                'tjuncDistance': float(self.tjunc_distance.get())
            }

            if mode_str == 'On Screen Size':
                settings['mode'] = 'on_screen_size'
                settings['onScreenSize'] = int(string_vars['onScreenSize'].get())
            else: # Triangle Ratio
                settings['mode'] = 'triangle_ratio'
                settings['triangleRatio'] = float(string_vars['triangleRatio'].get())

            pipeline.append({'type': 'standard_reduction', 'settings': settings})
            
            # Add post-reduction steps
            pipeline.append({'type': 'rename_nodes'})
            pipeline.append({'type': 'export'})
            pipeline.append({'type': 'tag_glb', 'settings': {'key': 'tag', 'value': 'simplygon'}})

            config['lods'][level] = {'pipeline': pipeline}

        return config

    def start_processing(self):
        """Validates UI, builds a config, and starts the pipeline controller."""
        try:
            config = self.build_config_from_ui()
        except ValueError as e:
            messagebox.showerror("Validation Error", str(e))
            return
        except Exception as e:
            messagebox.showerror("Configuration Error", f"An error occurred while building the configuration: {e}")
            return


        self.run_button.config(state="disabled")
        self.progress['value'] = 0
        self.progress_label.config(text="Starting...")

        self.log_text.config(state='normal'); self.log_text.delete(1.0, tk.END); self.log_text.config(state='disabled')
        for label in self.lod_result_labels.values(): label.config(text="-")

        callbacks = {'log': self.log, 'update_progress': self.update_progress, 'update_lod_result': self.update_lod_result, 'processing_finished': self.processing_finished, 'show_error': messagebox.showerror }

        self.controller_thread = threading.Thread(target=PipelineController(config, callbacks).run)
        self.controller_thread.daemon = True
        self.controller_thread.start()

    # --- Thread-safe callbacks for the processing logic ---
    def log(self, message):
        def append():
            self.log_text.config(state='normal')
            self.log_text.insert(tk.END, message + "\n")
            self.log_text.see(tk.END)
            self.log_text.config(state='disabled')
        if self.master: self.master.after(0, append)

    def update_progress(self, value, text):
        def update():
            self.progress['value'] = value * 100
            self.progress_label.config(text=text)
        if self.master: self.master.after(0, update)

    def update_lod_result(self, lod_level, poly_count):
        def update():
            if lod_level in self.lod_result_labels:
                self.lod_result_labels[lod_level].config(text=f"{poly_count:,}")
        if self.master: self.master.after(0, update)

    def processing_finished(self, success=True):
        def finalize():
            self.run_button.config(state="normal")
            self.progress_label.config(text="Processing Complete!" if success else "Finished with Errors.")
            if success: self.progress['value'] = 100
        if self.master: self.master.after(0, finalize)


if __name__ == '__main__':
    root = tk.Tk()
    app = Application(master=root)
    app.mainloop()