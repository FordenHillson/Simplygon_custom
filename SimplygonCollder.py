# Copyright (c) Microsoft Corporation. 
# Licensed under the MIT License. 
  
import math
import os
import sys
import glob
import gc
import threading
import tkinter as tk
from tkinter import filedialog
  
from pathlib import Path
from simplygon10 import simplygon_loader
from simplygon10 import Simplygon
  
  
def LoadScene(sg: Simplygon.ISimplygon, path: str):
    # Create scene importer 
    sgSceneImporter = sg.CreateSceneImporter()
    sgSceneImporter.SetImportFilePath(path)
    # Run scene importer. 
    importResult = sgSceneImporter.Run()
    if Simplygon.Failed(importResult):
        raise Exception('Failed to load scene.')
    sgScene = sgSceneImporter.GetScene()
    return sgScene
  
def SaveScene(sg: Simplygon.ISimplygon, sgScene: Simplygon.spScene, path: str):
    # Create scene exporter. 
    sgSceneExporter = sg.CreateSceneExporter()
    sgSceneExporter.SetExportFilePath(path)
    sgSceneExporter.SetScene(sgScene)
    # Run scene exporter. 
    exportResult = sgSceneExporter.Run()
    if Simplygon.Failed(exportResult):
        raise Exception('Failed to save scene.')
  
def CheckLog(sg: Simplygon.ISimplygon):
    # Check if any errors occurred. 
    hasErrors = sg.ErrorOccurred()
    if hasErrors:
        errors = sg.CreateStringArray()
        sg.GetErrorMessages(errors)
        errorCount = errors.GetItemCount()
        if errorCount > 0:
            print('CheckLog: Errors:')
            for errorIndex in range(errorCount):
                errorString = errors.GetItem(errorIndex)
                print(errorString)
            sg.ClearErrorMessages()
    else:
        print('CheckLog: No errors.')
    # Check if any warnings occurred. 
    hasWarnings = sg.WarningOccurred()
    if hasWarnings:
        warnings = sg.CreateStringArray()
        sg.GetWarningMessages(warnings)
        warningCount = warnings.GetItemCount()
        if warningCount > 0:
            print('CheckLog: Warnings:')
            for warningIndex in range(warningCount):
                warningString = warnings.GetItem(warningIndex)
                print(warningString)
            sg.ClearWarningMessages()
    else:
        print('CheckLog: No warnings.')
    # Error out if Simplygon has errors. 
    if hasErrors:
        raise Exception('Processing failed with an error')

def SelectInputFile():
    """Open file dialog to select input file"""
    # Create a hidden tkinter root window
    root = tk.Tk()
    root.withdraw()  # Hide the main window
    
    # Open file dialog
    file_path = filedialog.askopenfilename(
        title="Select Input File",
        filetypes=[
            ("3D Model Files", "*.obj;*.fbx;*.dae;*.3ds;*.ply"),
            ("OBJ files", "*.obj"),
            ("FBX files", "*.fbx"),
            ("All files", "*.*")
        ]
    )
    
    # Destroy the root window
    root.destroy()
    
    return file_path

def SelectOutputFile():
    """Open file dialog to select output file location"""
    # Create a hidden tkinter root window
    root = tk.Tk()
    root.withdraw()  # Hide the main window
    
    # Open save file dialog
    file_path = filedialog.asksaveasfilename(
        title="Save Output File As",
        defaultextension=".fbx",
        filetypes=[
            ("FBX files", "*.fbx"),
            ("OBJ files", "*.obj"),
            ("All files", "*.*")
        ]
    )
    
    # Destroy the root window
    root.destroy()
    
    return file_path
  
def RunReduction(sg: Simplygon.ISimplygon):
    # Select input file
    print("Please select the input file...")
    input_file = SelectInputFile()
    
    if not input_file:
        print("No input file selected. Exiting...")
        return
    
    # Load scene to process.     
    print(f"Loading scene: {input_file}")
    sgScene = LoadScene(sg, input_file)
    
    # Create the reduction processor. 
    sgQuadReductionProcessor = sg.CreateQuadReductionProcessor()
    sgQuadReductionProcessor.SetScene( sgScene )
    sgQuadReductionSettings = sgQuadReductionProcessor.GetQuadReductionSettings()
    
    # Set OnScreenSize target. OnScreenSize and MaxDev are recommended.  
    # Note that if you use one of the polygon-count derived targets, both true triangles and 
    # implicitly linked quads are included. 
    # Since the quad reducer only attempts to remove quads, if you have an asset with a lot of 
    # triangles, that will affect the polyvcount and ratio and the reduction might not do what you 
    # expect. 
    sgQuadReductionSettings.SetReductionTargets( Simplygon.EStopCondition_All, False, False, False, True )
    sgQuadReductionSettings.SetReductionTargetOnScreenSize( 50 )
    
    # Start the reduction process.     
    print("Starting the reduction process...")
    sgQuadReductionProcessor.RunProcessing()
    
    # Select output file
    print("Please select where to save the output file...")
    output_file = SelectOutputFile()
    
    if not output_file:
        print("No output file selected. Exiting...")
        return
    
    # Save processed scene.     
    print(f"Saving processed scene to: {output_file}")
    SaveScene(sg, sgScene, output_file)
    
    # Check log for any warnings or errors.     
    print("Check log for any warnings or errors.")
    CheckLog(sg)
    
    print(f"\nProcessing complete!")
    print(f"Input: {input_file}")
    print(f"Output: {output_file}")
  
if __name__ == '__main__':
        sg = simplygon_loader.init_simplygon()
        if sg is None:
            exit(Simplygon.GetLastInitializationError())
  
        RunReduction(sg)
  
        sg = None
        gc.collect()