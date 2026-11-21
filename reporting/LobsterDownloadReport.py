from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException, ElementClickInterceptedException, TimeoutException, StaleElementReferenceException, MoveTargetOutOfBoundsException 
from selenium.webdriver import ActionChains
import time
import os
import logging
import datetime
import psutil

def main():
    
    # Get directory where the script is currently located
    script_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(script_dir, "logs")
    log_file = os.path.join(log_dir, "report_download_automation.log")

    # Create the directory if it doesn't exist
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)
        print(f"Log folder couldn't be found, create new one under the following path: '{log_dir}'")
    else:
        print(f"Log folder initialized under the path: '{log_dir}'")

    # Download folder where excel files get saved to
    DOWNLOAD_DIRECTORY_TESTSYS = os.path.join(script_dir, "data", "xml_filter_reports", "test_system")
    DOWNLOAD_DIRECTORY_PRODSYS = os.path.join(script_dir, "data", "xml_filter_reports", "prod_system")
    DOWNLOAD_DIRECTORY_NCTSYS = os.path.join(script_dir, "data", "xml_filter_reports", "nct_system")
    DOWNLOAD_DIRECTORY_NCPSYS = os.path.join(script_dir, "data", "xml_filter_reports", "ncp_system")
    
    USERNAME = ""
    PASSWORD = ""
    
    if not os.path.exists(DOWNLOAD_DIRECTORY_TESTSYS):
        os.makedirs(DOWNLOAD_DIRECTORY_TESTSYS)
    if not os.path.exists(DOWNLOAD_DIRECTORY_PRODSYS):
        os.makedirs(DOWNLOAD_DIRECTORY_PRODSYS)
    if not os.path.exists(DOWNLOAD_DIRECTORY_NCTSYS):
        os.makedirs(DOWNLOAD_DIRECTORY_NCTSYS)
    if not os.path.exists(DOWNLOAD_DIRECTORY_NCPSYS):
        os.makedirs(DOWNLOAD_DIRECTORY_NCPSYS)

    # Configure logging to write to a .log file and console
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s - %(name)s - %(levelname)s: %(message)s',
                        datefmt='%d-%m-%Y %H:%M:%S',
                        handlers=[
                            logging.FileHandler(log_file),  # Logs to a file
                            logging.StreamHandler()  # Logs to the console
                        ])
    logger = logging.getLogger(__name__)

    # Allowed parameters for function 'get_used_functions_profile_report':
    ALLOWED_PARAMETERS = {"Test", "Prod", "NCT", "NCP"}
    
    # ====================================================================== #
    
    # def close_firefox_processes():
    #     """Attempt to close all Firefox and geckodriver processes"""
    #     for proc in psutil.process_iter(['name']):
    #         if proc.info['name'] in ['firefox', 'geckodriver']:
    #             try:
    #                 proc.terminate()
    #             except Exception as e:
    #                 logger.warning(f"Could not terminate process: {e}")

    def rename_downloaded_file_to_current_system(system_name: str,download_path: str):
        try:
            logger.info("Renaming report file with Lobster system name so it can be identifiable easily.")
            old_filename = [f for f in os.listdir(download_path) if os.path.isfile(os.path.join(download_path, f))]
            new_filename = old_filename[0].split(".")

            # Date and Time for file
            now = datetime.datetime.now()
            date_now = now.strftime("%d.%m.%Y")
            
            # Rename file
            os.rename(os.path.join(download_path, old_filename[0]), os.path.join(download_path, f"{new_filename[0]}_{date_now}_{system_name}System.xml"))
            logger.info(f"Renaming from: '{old_filename[0]}' to '{new_filename[0]}_{system_name}System.xml'.")
            logger.info("Report file renamed successfully.")
        except FileExistsError:
            logger.error(f"File '{new_filename[0]}_{date_now}_{system_name}System.xml' already exists.")


    def download_used_functions_profile_report(system_name: str):
        """Downloads the Profile Report 'Used Functions' XML file to the specified system.

        Args:
            system_name (str): Lobster system name to access. ALLOWED VALUES: Test or Prod
        """
        
        #close_firefox_processes()
        driver = None
        
        if system_name not in ALLOWED_PARAMETERS:
            raise ValueError(f"Invalid value for system_name: {system_name}. Allowed values are: {', '.join(ALLOWED_PARAMETERS)}")
        
        try:

            options = webdriver.FirefoxOptions()
            # options.add_argument("-headless") # * If the '-headless' line is NOT commented out, it seems that Selenium cannot navigate a WebApp context menu and will run on an Exception *
            options.set_preference("browser.download.folderList", 2)
            options.set_preference("browser.download.manager.showWhenStarting", False)

            # Sets the download folder for the correct system
            if system_name == "Test":
                options.set_preference("browser.download.dir", DOWNLOAD_DIRECTORY_TESTSYS)
                lobster_report_url = "http://nesist02/_data/mod.profiles"
            elif system_name == "Prod":
                options.set_preference("browser.download.dir", DOWNLOAD_DIRECTORY_PRODSYS)
                lobster_report_url = "http://nesis002/_data/mod.profiles" 
            elif system_name == "NCT":
                options.set_preference("browser.download.dir", DOWNLOAD_DIRECTORY_NCTSYS)
                lobster_report_url = "http://nesis002/_data/mod.profiles" 
            elif system_name == "NCP":
                options.set_preference("browser.download.dir", DOWNLOAD_DIRECTORY_NCPSYS)
                lobster_report_url = "http://nesis002/_data/mod.profiles" 

            options.set_preference("browser.helperApps.neverAsk.saveToDisk", "application/vnd.ms-excel, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            options.set_preference("dom.disable_beforeunload", True)

            driver = webdriver.Firefox(options=options)
            driver.maximize_window()

            # Login Form Element Locators
            username_element = "input-vaadin-text-field-10"  # By.ID
            password_element = "input-vaadin-password-field-11"  # By.ID
            login_button_element = "vaadin-button"  # By.TAG_NAME

            try:
                logger.info("Script started...")
                driver.get(lobster_report_url)
                WebDriverWait(driver, 10).until(lambda d: d.title)
                title = driver.title
                logger.info(f"Page title: '{title}'.")
            
                if title == "_data: Login":
                    logger.info("Login page detected.")
                    username_input = WebDriverWait(driver, 6).until(EC.presence_of_element_located((By.ID, username_element)))
                    password_input = WebDriverWait(driver, 6).until(EC.presence_of_element_located((By.ID, password_element)))
                    login_button = WebDriverWait(driver, 6).until(EC.element_to_be_clickable((By.CSS_SELECTOR, login_button_element)))
    
                    # Enter credentials
                    username_input.send_keys(USERNAME)
                    password_input.send_keys(PASSWORD)
                    # Click the login button
                    login_button.click()
                    logger.info("Clicked login button.")
                    # Wait to ensure the login process completes
                    WebDriverWait(driver, 6).until(lambda d: d.title != "_data: Login")
                    
                try:
                    login_success_message = f"Logged in successfully, current page title is: '{title}'."
                    logger.info(login_success_message)
                    
                    time.sleep(2)
                    logger.info("Trying to enter '*_V4_Placeholder_for_profile_report_(jz)' in search field for Profiles.")
                    search_for_profile_element = WebDriverWait(driver,6).until(EC.presence_of_element_located((By.XPATH, "/html[1]/body[1]/div[1]/flow-container-data-3076010[1]/div[1]/div[1]/div[2]/div[2]/div[1]/div[2]/div[1]/div[1]/vaadin-split-layout[1]/vaadin-grid[2]/vaadin-grid-cell-content[11]/flow-component-renderer[1]/vaadin-text-field[1]/input[1]")))
                    search_for_profile_element.click()
                    search_for_profile_element.send_keys("*_V4_Placeholder_for_profile_report_(jz)")
                    logger.info("Entered '*_V4_Placeholder_for_profile_report_(jz)' in the search field.")
                    
                    time.sleep(2)
                    first_profile = WebDriverWait(driver,6).until(EC.presence_of_element_located((By.CSS_SELECTOR, ".view-frame__content > div:nth-child(1) > vaadin-split-layout:nth-child(1) > vaadin-grid:nth-child(2) > vaadin-grid-cell-content:nth-child(60)")))
                    ActionChains(driver).move_to_element(first_profile).context_click().perform()
                    logger.info("Right clicked first profile found.")
                    
                    WebDriverWait(driver, 6).until(EC.visibility_of_element_located((By.CSS_SELECTOR,".vaadin-menu-list-box")))
                    logger.info("Context menu found.")
                    time.sleep(1)
                    
                    option_report_for = WebDriverWait(driver,6).until(EC.visibility_of_element_located((By.CSS_SELECTOR, "vaadin-context-menu-item.vaadin-menu-item:nth-child(23) > div:nth-child(1) > div:nth-child(2) > span:nth-child(1)"))) # It's the 18th Row in the Context Menu
                    ActionChains(driver).move_to_element(option_report_for).perform()
                    logger.info("Moving to option 'Report for...'")
                    
                    time.sleep(1)
                    option_all_profiles = WebDriverWait(driver,6).until(EC.visibility_of_element_located((By.CSS_SELECTOR, "vaadin-context-menu-item.vaadin-context-menu-parent-item:nth-child(2) > div:nth-child(1) > div:nth-child(2) > span:nth-child(1)")))
                    ActionChains(driver).move_to_element(option_all_profiles).perform()
                    logger.info("Moving to option 'All profiles'")
                    
                    time.sleep(1) # If this time.sleep is removed, the correct element is found but for some reason the "mouse" moves up to a wrong element WTF?
                    option_used_functions_in_all_profiles = WebDriverWait(driver,6).until(EC.visibility_of_element_located((By.CSS_SELECTOR, "body > vaadin-context-menu-overlay:nth-child(12) > vaadin-context-menu-list-box:nth-child(1) > vaadin-context-menu-item:nth-child(1) > div:nth-child(1) > div:nth-child(2) > span:nth-child(1)")))
                    ActionChains(driver).move_to_element(option_used_functions_in_all_profiles).perform()
                    option_used_functions_in_all_profiles.click()
                    logger.info("Clicking on option 'Used functions in all profiles'")
                    logger.info("Download started...")
                    
                    time.sleep(7)
                    file_downloaded = True
                    
                except (TimeoutException, MoveTargetOutOfBoundsException):
                    logger.error("Fatal error occurred while trying to navigate to the 'Report for...' context menu.")
                    file_downloaded = False
                    
                try:
                    # Find logout button
                    logger.info("Logging out...")
                    avatar_picture = WebDriverWait(driver,6).until(EC.presence_of_element_located((By.CLASS_NAME, "app-bar__avatar")))
                    avatar_picture.click()
                    logout_button  = WebDriverWait(driver,6).until(EC.presence_of_element_located((By.CSS_SELECTOR, ".danger > div:nth-child(1) > div:nth-child(2) > span:nth-child(1)")))
                    logout_button.click()
                    confirm_button = WebDriverWait(driver, 6).until(EC.presence_of_element_located((By.XPATH, '//vaadin-button[@slot="confirm-button" and @role="button" and @theme="primary"]')))
                    time.sleep(0.5)
                    confirm_button.click()
                except ElementClickInterceptedException:
                    logger.warning("Confirmation button click intercepted. Waiting for the obscuring element to disappear...")
                    WebDriverWait(driver, 6).until(EC.invisibility_of_element_located((By.CSS_SELECTOR, "vaadin-notification-card")))
                    confirm_button.click()
                    logger.info("Obscuring element disappeared, logging out...")
                    
                # Success Logout message
                webdriver_close_message = "Logged out. Task completed, closing WebDriver."
                logger.info(webdriver_close_message)
                length = len(webdriver_close_message)
                logger.info("-" * length)
                
                # Renaming file to be easily identifiable when Lobster processes it
                if system_name == "Test" and file_downloaded:
                    rename_downloaded_file_to_current_system(system_name, DOWNLOAD_DIRECTORY_TESTSYS)
                elif system_name == "Prod" and file_downloaded:
                    rename_downloaded_file_to_current_system(system_name, DOWNLOAD_DIRECTORY_PRODSYS)
                    
            except Exception as ex:
                logger.error(f"An exception occurred of type {type(ex).__name__}: {str(ex)}")


        except Exception as ex:
            logger.error(f"An exception occurred of type {type(ex).__name__}: {str(ex)}")

        finally:
            if driver:
                driver.quit()
    
    # Start
    for system in ["Test", "Prod", "NCT", "NCP"]:
        download_used_functions_profile_report(system)
    # download_used_functions_profile_report("Test")
    # ====================================================================== #

if __name__ == "__main__":
    main()

