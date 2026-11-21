from lxml import etree as ET
from pydantic import BaseModel
from icecream import ic
from collections import Counter
import csv
import os
import sys
import re


class XMLReportToCSV(BaseModel):
    """Class to convert the selected XML profile report to CSV format.
    This class reads an XML report file, extracts relevant data, and writes it to a CSV file.
    Attributes:
        xml_report_file (str): Path to the input XML report file.
        output_csv_file (str): Path to the output CSV file.
    Methods:
        convert_xml_report_to_csv(): Parses the XML file and writes the data to a CSV file.
    
    Example:
        converter = XMLReportToCSV("path/to/report.xml", "output.csv")
        
        converter.convert_xml_report_to_csv()
    """
    
    xml_report_file: str
    output_csv_file: str
    
        
    def create_output_directory(self):
        """Create the output directory if it does not exist."""
        output_dir = os.path.dirname(self.output_csv_file)
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
            
    
    def convert_xml_report_to_csv(self, force_overwrite: bool = False):
        """Creates the xml report as a csv file
            Is has no arguments, but uses the xml_report_file and output_csv_file attributes of the class.
        Args:
            force_overwrite (bool): If True, overwrites existing files. Defaults to False.
        Raises:
            ValueError: If both xml_report_file and output_csv_file are not specified.
            FileExistsError: If the output CSV file or XML report file already exists and force_overwrite is False.
        """
        
        self.create_output_directory()  # Ensure the output directory exists
        
        if self.xml_report_file is None and self.output_csv_file is None:
            raise ValueError("XML report file and output CSV file must be specified.")
        
        if not force_overwrite:
            if os.path.exists(self.output_csv_file) and os.path.isfile(self.output_csv_file):
                raise FileExistsError(f"Output CSV file '{self.output_csv_file}' already exists. File will not be overwritten, please choose a different name or delete the existing file.")


        # Parse the XML file
        tree = ET.parse(self.xml_report_file)
        root = tree.getroot()

        # Collect all unique attribute names across all elements
        attribute_headers = set()
        rows = []

        # Traverse all elements
        for elem in root.iter():
            element_text = elem.text.strip() if elem.text else "None"
            row_data = {"Tag": elem.tag,
                        "Tag Text": element_text}  # Include the tag name for each row
            for attr, value in elem.attrib.items():
                attribute_headers.add(attr)  # Collect attribute names dynamically
                row_data[attr] = value       # Store the attribute value
            rows.append(row_data)

        # Ensure consistent order of headers
        headers = ["Tag", "Tag Text"] + sorted(attribute_headers)

        # Write to CSV
        with open(self.output_csv_file, "w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=headers, extrasaction="ignore", delimiter=",", quotechar='"', quoting=csv.QUOTE_ALL)
            writer.writeheader() # Write the header row
            writer.writerows(rows) # Write data rows


class CSVToData(BaseModel):
    """Class to convert CSV data to a structured format.
    This class reads a CSV file and processes its content into a structured format.
    
    Attributes:
        csv_file (str): Path to the input CSV file.
        
    Methods:
        - read_csv(): 
            - Reads the CSV file and processes its content.
        - write_csv_data_to_text(text_file_path:str): 
            - Writes the CSV data as dictionary to a text file, useful for debugging.
        - get_filter_id_from_csv(): 
            - Extracts filter IDs from the CSV data.
        - get_profile_name_from_csv(): 
            - Extracts profile names from the CSV data.
        - get_used_times_in_profile_from_csv(): 
            - Extracts used times in profile from the CSV data.
        - group_profiles_per_filter(): 
            - Groups profiles per filter from the CSV data.
        - export_grouped_data_to_csv(grouped_data:dict, output_file:str): 
            - Exports grouped profile data per filter to a CSV file.
    
    Example:
        csv_data = CSVToData("path/to/data.csv")
        
        data = csv_data.read_csv()
    """
    
    csv_file: str
    
    def check_if_csv_file_exists(self):
        if not os.path.exists(self.csv_file):
            raise FileNotFoundError("CSV File does not exist.")
    
    
    def read_csv(self):
        """Read CSV File

        Returns:
            list: List of rows of read csv file.
        """
        self.check_if_csv_file_exists() # Check before doing anything
        with open(self.csv_file, "r", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            return [row for row in reader]  # Return list of dictionaries
    
    
    def write_csv_data_to_text(self, text_file_path:str):
        """Writes the CSV data to a text file."""
        data = self.read_csv()
        
        # Check if the output directory for the text file exists, if not create it
        text_file_output = os.path.dirname(text_file_path)

        if not os.path.exists(text_file_output):
            os.makedirs(text_file_output, exist_ok=True)
        
        with open(text_file_path, "w", encoding="utf-8") as file:
            for row in data:
                file.write(str(row) + "\n")
    
    
    def get_filter_id_and_name_from_csv(self):
        """Extracts filter IDs and filter name from the CSV data.
        Returns:
            dict: A dictionary where keys are filter IDs and values are lists of dictionaries containing filter names.
        """
        
        data = self.read_csv() #  list[dict[str | Any, str | Any]]
        id_name_dict = {}
        for row in data:
            if row.get("Tag") == "filter":
                filter_id = row.get("id")
                filter_name = row.get("name")
                if filter_id and filter_name:
                    id_name_dict[filter_id] = filter_name
                    
        return id_name_dict
    
    
    def split_filter_id(self, filter_id: str):
        # Extract '2' and 'copy(field/value/variable)' from '2 (copy(field/value/variable))'
        match = re.match(r'\s*(.+?)\s*\((.+)\)\s*$', filter_id)
        if match:
            filter_id_part = match.group(1).strip()
            filter_description = match.group(2).strip()
            return filter_id_part, filter_description
        else:
            return filter_id, ''  # fallback if pattern doesn't match
    
    
    def get_profile_name_from_csv(self):
        """Extracts profile names from the CSV data."""
        data = self.read_csv()
        profile_names = [row.get("name") for row in data if "name" in row and row.get("name") != '']
        return profile_names
    
    
    def get_used_times_in_profile_from_csv(self):
        """Extracts used times in profile from the CSV data."""
        data = self.read_csv()
        used_times = [row.get("used") for row in data if "used" in row and row.get("used") != '']
        return used_times
        
        
    def group_profiles_per_filter(self):
        """Groups profiles per filter from the CSV data."""
        data = self.read_csv()
        grouped_data = {}

        current_filter_id = None  # Track the active filter

        for row in data:
            tag = row.get("Tag")

            if tag == "filter":
                current_filter_id = row.get("id")
                current_filter_name = row.get("name")
                if current_filter_id not in grouped_data:
                    grouped_data[f"{current_filter_id} ({current_filter_name})"] = [{
                        "name": [],
                        "used": []
                    }]

            elif tag == "profile" and current_filter_id:
                profile_name = row.get("name")
                used_time = row.get("used")

                if profile_name and used_time:
                    grouped_data[f"{current_filter_id} ({current_filter_name})"][0]["name"].append(profile_name)
                    grouped_data[f"{current_filter_id} ({current_filter_name})"][0]["used"].append(used_time)

        return grouped_data
    

    def export_grouped_data_to_csv(self, grouped_data:dict, output_file:str):
        """Exports grouped profile data per filter to a CSV file.
        
        Args:
            grouped_data (dict): Dictionary containing grouped profile data per filter.
            output_file (str): File path for the final output CSV file.
        """
        
        # Check if the output directory exists, if not create it
        output_dir = os.path.dirname(output_file)
        
        if not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)
        
        with open(output_file, mode='w', newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(['profile_name', 'filter_id', 'filter_description', 'used'])

            for filter_id, records in grouped_data.items():
                id_part, description = self.split_filter_id(filter_id)
                for entry in records:
                    names = entry['name']
                    used = entry['used']
                    for name, used in zip(names, used):
                        
                        writer.writerow([name, id_part, description, used])


if __name__ == "__main__":
    
    def print_functions_by_id(dictionary_functions: dict):
        # Sort the filters by ID
        for key, value in dictionary_functions.items():
            ic(key, value)
            
    def check_if_no_deprecated_filter_in_csv_result(csv_file: str, deprecated_filters: list) -> bool:
        deprecated_counts = Counter()

        with open(csv_file, "r", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            for row in reader:
                filter_id = row.get('filter_id', '').strip()
                if filter_id in deprecated_filters:
                    deprecated_counts[filter_id] += 1

        for filter_id, count in deprecated_counts.items():
            print(f"Deprecated Filter ID '{filter_id}' found {count} times in CSV file {csv_file}.")

        return len(deprecated_counts) == 0  # True = no deprecated filters found
    
    def run_evaluation():
        # Class object initialization
        xml_function_filter_report = XMLReportToCSV(xml_report_file=xml_report_file_path, output_csv_file=csv_file_output_path) # XMLReportToCSV object
        csv_data = CSVToData(csv_file=csv_file_output_path) # CSVToData object

        # Converts the filter report that is XML to CSV filetype
        xml_function_filter_report.convert_xml_report_to_csv(force_overwrite=False)  # Convert XML to CSV, raises FileExistsError if csv file already exists!

        # CSVToData usage
        # csv_data.write_csv_data_to_text(text_file_path=text_file_output_path)  # Writes the CSV data to a text file for DEBUGGING purposes

        # Calls the method to group profiles per filter from the CSV data and returns a dictionary
        grouped_data_per_filter = csv_data.group_profiles_per_filter()

        csv_data.export_grouped_data_to_csv(grouped_data=grouped_data_per_filter, output_file=rf"data\final_csv_results\{system_name}_FinalExport.csv")
                    
    
    SYSTEM_NAME_DIRECTORY = "prod_system"
    # System name directory can be:
    # - nct_system = NESISNCT01
    # - ncp_system = NESISNCP01
    # - test_system = NESIST02
    # - prod_system = NESIS002
    
    # Switch case to determine system name based on directory for the file names/paths
    match SYSTEM_NAME_DIRECTORY:
        case "nct_system":
            system_name = "NESISNCT01"
        case "ncp_system":
            system_name = "NESISNCP01"  
        case "test_system":
            system_name = "NESIST02"
        case "prod_system":
            system_name = "NESIS002"

    try:
        
        deprecated_filters = ["3", "225" , "226" , "263" , "277" , "278" , "305" , "306" , "322" , "351" , "352" , "392" , "393", "5001", "2001" , "5000" , "2003"  , "5002" , "3007" , "2010" , "2004" , "2006" , "6003" , "6004" , "-15218452", "-1040712515"]
        
        # XML report file and CSV output file paths
        xml_report_file_path = fr"data\xml_filter_reports\{SYSTEM_NAME_DIRECTORY}\{system_name}_FilterReport.xml"
        csv_file_output_path = fr"data\filter_reports_converted_to_csv\{system_name}_FilterReport.csv"
        text_file_output_path = fr"data\filter_reports_as_text\{system_name}_FilterReport.txt" # if needed for debugging the dict, uses method write_csv_data_to_text of CSVToData class
        final_csv_result_file_path = fr"data\final_csv_results\{system_name}_FinalExport.csv"
        
    except NameError as ne:
        print(f"Error: {ne}. Please ensure SYSTEM_NAME_DIRECTORY is set correctly.\nValue can only be one of these: nct_system, ncp_system, test_system, prod_system.")
        sys.exit(1)
    
    # Run evaluation
    #run_evaluation()
    
    # Check for deprecated filters
    check_if_no_deprecated_filter_in_csv_result(final_csv_result_file_path, deprecated_filters)
    # ic(csv_data.get_filter_id_and_name_from_csv()) # Prints the filter IDs and names from the CSV data

    # print_functions = print_functions_by_id(csv_data.get_filter_id_and_name_from_csv())  # Sorts the filter IDs and names from the CSV data
