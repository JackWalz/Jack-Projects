#!/usr/bin/env python3

import argparse
import json
from pathlib import Path
import os
from abc import ABC, abstractmethod
from re import compile, search, IGNORECASE
import sys
from dataclasses import dataclass
from typing import Optional, List, Tuple
import subprocess

from logging import (
    getLogger,
    addLevelName,
    Formatter,
    FileHandler,
    StreamHandler,
    Logger,
    DEBUG,
    INFO,
    WARNING,
    ERROR,
    CRITICAL,
)

logger = getLogger()

# Extra logging flags
VERBOSE = 19
SUCCESS = 25

__LINE_CONT_RE = compile(r"^([^;]*)&")

@dataclass
class Command():
    command_str: str
    line_num: int

class ColorFormatter(Formatter):
    """
    Formats logging output to include color. Makes it easier for the user/planner
    to see when errors, warnings, or successes occur.
    """

    # Define ANSI color codes
    COLOR_CODES = {
        DEBUG: "\033[96m",  # Cyan
        VERBOSE: "\033[96m",  # Cyan
        SUCCESS: "\033[92m",  # Green
        WARNING: "\033[1;93m",# Bold Yellow "\033[94m",  # Dark Blue
        ERROR: "\033[91m",  # Red
        CRITICAL: "\033[91m\033[1m",  # Bold Red
        "RESET": "\033[0m",  # Reset color back to default settings
    }

    def __init__(
        self,
        fmt: str | None = None,
        datefmt: str | None = None,
    ):
        """
        Initialize formatter with format string and date format

        Parameters:
            fmt: Format string for log message
            datefmt: Format string for date/time
        """
        super().__init__(
            fmt=fmt,
            datefmt=datefmt,
            style="%",
        )

    def format(self, record):
        """
        Apply color codes based on log level

        Returns:
            log_message: The log message colorized if possible
        """
        log_message = super().format(record)
        color_code = self.COLOR_CODES.get(record.levelno, "")
        if color_code:
            return f"{color_code}{log_message}{self.COLOR_CODES['RESET']}"
        return log_message

def setup_logger(
    logger: Logger,
    log_file: Optional[Path],
    mode: str = "w",
    file_level: int = DEBUG,
    screen_level: int = INFO,
):
    """
    Create a logger for logging messages to a log file.

    Parameters:
        logger: The logger to be setup
        log_file: The file logs will be written to
        mode: The logging mode for the file
        file_level: The logging level for the file
        screen_level: The logging level for the screen
    """
    # Rename the log level names to make widths uniform
    addLevelName(CRITICAL, "CRIT ")
    addLevelName(ERROR, "ERROR")
    addLevelName(WARNING, "WARN ")
    addLevelName(SUCCESS, "SUCC ")
    addLevelName(INFO, "INFO ")
    addLevelName(VERBOSE, "VERB ")
    addLevelName(DEBUG, "DEBUG")

    # Get the root logger
    logger = logger or getLogger()
    logger.setLevel(DEBUG)
    logger.propagate = False  # Prevent log messages from being propagated to the root logger

    for handler in logger.handlers:
        logger.removeHandler(handler)

    # Set up date format and text format for both
    # log file and stream
    date_format = "%Y-%m-%d %H:%M:%S"

    ###########################################################################
    # File logging

    if log_file is not None:
        file_format = "%(asctime)s | %(levelname)s | %(message)s"
        # Setup a handler for writing to the log file
        # Create the logging file handle
        file_handler = FileHandler(log_file, mode=mode)

        # Set the log file handler's formatter
        formatter = Formatter(fmt=file_format, datefmt=date_format)
        file_handler.setFormatter(formatter)

        # Set the base logging level
        file_handler.setLevel(file_level)

        # Add the file handler to the logger
        logger.addHandler(file_handler)

    ###########################################################################
    # Screen logging

    screen_format = "%(message)s"
    # Setup a handler for writing to the screen
    # Create a logging stream handler
    stream_handler = StreamHandler()

    # Set the stream handler's formatter
    formatter = ColorFormatter(screen_format, date_format)
    stream_handler.setFormatter(formatter)

    # Set the base logging level
    stream_handler.setLevel(screen_level)

    # Add the stream handler to the logger
    logger.addHandler(stream_handler)

    logger.debug("Logging setup finished")

def combine_lines(index: int, lines: List[str]) -> Tuple[str, int]:
    """
    Function to aid in parsing scripts and combining lines

    Parameters:
        index: Starting index for the lines to be combined
        lines: The lines we are searching through

    Returns:
        line: The combined lines
    """
    # Get the line at the current index
    line = lines[index]
    # See if we event need to do this
    line_cont_match = search(__LINE_CONT_RE, line)
    while line_cont_match:
        # Extract the line info
        line = line_cont_match.group(1)

        # Add to index to go to next line
        index += 1

        # Grab next line and add it to previous line
        line += lines[index]

        # Now do our search again
        line_cont_match = search(__LINE_CONT_RE, line)

    return (line, index)

class CstolProcInfo():
    def __init__(self: Path,filepath:str):
        self.filepath = filepath
        self.filename = str(self.filepath).split("/")[-1]
        self.directory = str(self.filepath)[:(str(self.filepath).rfind("/"))]
        self.total_cmds = 0
        self.total_time = self.get_total_time()
       
    def get_total_time(self):
        bytes_per_second = self.get_bytes()
        logger.debug(f"total bytes per second is: {bytes_per_second}")
        filedict ={"filename":["checksum", "length", "num cmds"]}
        if self.filepath:
            filelist = [self.filename]
        else:
            logger.error("No valid file or directory provided for CommandFileTiming")
            return None
        i=0
        while i < len(filelist):
            inputfile = filelist[i]
            if "ld.prc" in inputfile:
                filedict[inputfile] = list(self.loadgencount(inputfile))
            else:
                #print(inputfile)
                cmdload = self.icmd_load(inputfile, self.directory)
                filedict[inputfile] = [cmdload[0], cmdload[1], cmdload[2]]
                for name in cmdload[3]:
                    filelist.append(name)
            i += 1
        totalcmds = 0
        logger.debug(f"The files that get started from with {self.filename} are: {filelist}")
        for key, value in filedict.items():
            if isinstance(value[2], int):
                totalcmds += value[2]
        logger.debug(f"Total commands in {self.filename}: {totalcmds}")
        self.total_cmds = totalcmds
        time_to_complete = totalcmds + bytes_per_second+8
        return time_to_complete

    def get_bytes(self):
        filepath = str(self.filepath)
        
        file_bytes = os.path.getsize(self.filepath)
        file_kbytes = file_bytes / 1024

        return file_kbytes
    
    def loadgencount(self,inputfile):
        findcksum = ";32 bit XOR checksum"
        findlength = ";Length in dwords"
        findcmds = "let $cmd_count = ($cmd_count +"
        filepath = Path(self.directory+"/"+inputfile)
        f= Cstol(filepath)
        lines = f.get_lines()
        cksum = [line.strip().split()[5] for line in lines if findcksum in line]
        length = [line.strip().split()[5] for line in lines if findlength in line]
        numcmd = [int(line.strip().split()[5][-3]) for line in lines if findcmds in line]
        if len(cksum) != 1 or len(length) != 1 or len(numcmd) != 1:
            logger.warning(f"Unexpected number of checksum, length, or command count lines found in {self.filename}.")
            exit(1)
        hex_length = int(length[0][2:],16)
        if hex_length > int("0x400",16):
            logger.error(f"Error: The file {self.filename} has a length of {hex_length}, which exceeds the maximum allowed length of 0x40000000.")
        elif hex_length > int("0x100",16):
            logger.warning(f"Warning: The file {self.filename} has a length of {hex_length}, which exceeds the recommended length of 0x10000000.")
        else:
            logger.debug(f"The file {self.filename} has a length of {hex_length}, which is within the acceptable range.")

        return cksum[0], length[0], numcmd[0]
    
    def icmd_load(self, myfile, path):
        findldgen = "start suda"
        findcmds = "cmd suda"
        fullfile = self.filepath
        logger.debug(f"Analyzing {fullfile} for loadgen and command count")

        with open(fullfile, 'r') as file:
            lines = file.readlines()
        startfiles = [line.strip().split()[1]+".prc" for line in lines if findldgen in line.lower()]
        cmdcount = len([line.strip() for line in lines if findcmds in line.lower()])

        return "N/A", "TBD", cmdcount, startfiles

class File(ABC):
    """
    Abstract base class for any file. File type must be more specific, types defined below
    """
    def __init__(self, filepath: Path) -> None:
        self.filepath = filepath
        self.extension = self.check_file_extension()
        self.__lines = []
    
        self.read(filepath)

    def get_lines(self):
        """
        Getter for each line in the file
        """
        return self.__lines

    def read(self, filepath: Path) -> List[str]:
        """
        Read and assign lines in the file
        """
        lines = filepath.read_text().splitlines()
        self.__lines = list(map(str.strip, lines))

    def check_file_extension(self) -> str:
        """Return the file extension"""
        return Path(self.filepath).suffix
    
    @abstractmethod
    def parse(self):  
        """Abstract method to parse the lines of a file"""
        pass

class Cstol(File):
    FILENAME_RE = compile(r"^proc\s+(\S+)", IGNORECASE)
    CMD_RE = compile(r"^\s*cmd", IGNORECASE)
    START_RE = compile(r"^\s*start\s+(\S+)\s*([^;]*).*", IGNORECASE)
    CSTOL_VOLTAGE_VARIABLE_RE = compile(r"DECLARE VARIABLE (.*) = (.*)$",IGNORECASE)

    def __init__(self, filepath: Path):
        super().__init__(filepath)
        self.__commands = []
        self.__cstol_variables = []
        
        self.parse()

    def get_commands(self): return self.__commands

    def get_cstol_variables(self): return self.__cstol_variables
    
    def parse(self):
        lines = self.get_lines()
        lines_len = len(lines)
        index = 0
        # Loop through parsed lines
        #print("parsing stuff")
        while index < lines_len:
            line = lines[index]

            # Skip line if it is empty or if it starts with a ';' i.e. it is a comment
            if not line or line.startswith(";"):
                index += 1
                continue

            # Try to pull filename
            file_match = search(self.FILENAME_RE, line)
            #print(file_match)
            if file_match:
                # .script_name may be redundant
                self.script_name = file_match.group(1).strip()
                index += 1
                continue
            #print(line,index)
            line, end_index = combine_lines(index, lines)

            index = end_index + 1

            cmd_match = search(self.CMD_RE, line)
            start_match = search(self.START_RE, line)
            cstol_variable_match = search(self.CSTOL_VOLTAGE_VARIABLE_RE,line)

            if cstol_variable_match:
                self.__cstol_variables.append({
                    "variable_name":cstol_variable_match.group(1),
                    "value":cstol_variable_match.group(2)    
                    }
                )

            if cmd_match:
                # Pull out necessary info for a command
                self.__commands.append(Command(line.split(";")[0].strip(), index))

            elif start_match:
                # Pull out necessary info for proc command
                # TODO: make a class here too for start proc commands
                logger.debug(f"Proc start found: {line}")  

def main():
    # Parse command-line arguments
    parser = argparse.ArgumentParser(
        description="Find files and check their current versions."
    )

    parser.add_argument(
        "directory",
        help="directory to search in /lasp/suda/var/planning/work"
    )

    args = parser.parse_args()
    directory_to_search = args.directory

    # Read JSON configuration file
    try:
        with open("config.json", "r") as config_file:
            config = json.load(config_file)

        source_dir = config["source_directory"]
        version_dir = Path(config["version_directory"])

    except (FileNotFoundError, json.JSONDecodeError, KeyError) as error:
        print(f"Error reading configuration file: {error}")
        sys.exit(1)

    # Verify directories exist
    if not os.path.isdir(source_dir):
        print(f"Source directory does not exist: {source_dir}")
        sys.exit(1)

    if not os.path.isdir(version_dir):
        print(f"Version directory does not exist: {version_dir}")
        sys.exit(1)

    full_directory = Path(os.path.join(source_dir,directory_to_search))
    dat_files = list(full_directory.glob("*.dat"))
    for dat_file in dat_files:
        dat_filename = dat_file.name
        new_dat_filename = dat_filename.replace("-","_").split(".")[0]+".prc"
        print("================================================")
        print(f"Full dat Filename in {str(full_directory)}: {dat_filename}")
        print(f"Size kbytes: {dat_file.stat().st_size/1000}")
        print(f"Size kib: {dat_file.stat().st_size/1024}")
        prc_file = list(version_dir.glob(new_dat_filename))[0]
        cstol_proc_info = CstolProcInfo(prc_file)
        print(f"Full prc Filename: {prc_file.name}")
        print(f"Total commands: {cstol_proc_info.total_cmds}")
        try: 
            ident_result = subprocess.run(["ident",str(prc_file)],capture_output=True,text=True,check=True)
            version_number = search(r"\$Revision: (.*) \$",ident_result.stdout)
            print(f"Version number: {version_number.group(1)}")
        except AttributeError:
            print(f"Version number: Unknown using 'ident {str(prc_file)}'")


if __name__ == "__main__":
    main()
