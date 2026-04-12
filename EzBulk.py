import os
import sys
import re
from pathlib import Path
import pandas as pd
import customtkinter as ctk
from tkinter import filedialog

class EzBulkApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("EzBulk 3.0")
        self.geometry("760x550")
        self.resizable(False, False)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.file_path = ctk.StringVar()
        self.status_text = ctk.StringVar(value="Status: File not selected.")
        # Toggle between OLD and NEW Excel formats
        self.format_var = ctk.StringVar(value="OLD")
        
        self.main_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.main_frame.pack(pady=10, padx=10, fill="both", expand=True)
        
        self.create_layout()

        # This dict will map casino_name -> {"transaction": ctk.BooleanVar, "funds": ctk.BooleanVar}
        self.casino_checkboxes = {}
    
    def create_layout(self):
        # --- Left Panel: instructions ---
        instruction_frame = ctk.CTkFrame(self.main_frame, width=300, height=250, fg_color="#333333")
        instruction_frame.place(x=20, y=20)
        
        instruction_text = (
            "Before you start, rename the columns as follows:\n\n"
            "Casino Name → casino_name\n"
            "External Player ID → extplayerid\n"
            "Screen name → screen_name\n"
            "Player Currency → currency\n"
            "Transaction IDs → transactions\n"
            "Player Stake → stake\n"
            "Player Refund → total_refund\n\n"
            "Optional:\n"
            "Player Game ID → player_game_id"
        )
        label_instructions = ctk.CTkLabel(instruction_frame, text=instruction_text, justify="left")
        label_instructions.pack(padx=10, pady=(10, 20), fill="both", expand=True)

        # --- Right Panel: user inputs ---
        input_frame = ctk.CTkFrame(self.main_frame, width=250, height=300)
        input_frame.grid_propagate(False)
        input_frame.place(x=400, y=20)
        
        ctk.CTkLabel(input_frame, text="Enter name:").pack(anchor="w", padx=10, pady=2)
        self.name_entry = ctk.CTkEntry(input_frame)
        self.name_entry.pack(fill="x", padx=10, pady=2)
        
        ctk.CTkLabel(input_frame, text="Reason for refund:").pack(anchor="w", padx=10, pady=2)
        self.reason_entry = ctk.CTkTextbox(input_frame, height=80)
        self.reason_entry.pack(fill="both", padx=10, pady=5, expand=True)
        
        ctk.CTkLabel(input_frame, text="Position").pack(anchor="w", padx=10, pady=2)
        # For simplicity, let's have a small dropdown or let user type
        self.position_var = ctk.StringVar(value="Service Support Specialist")
        self.position_dropdown = ctk.CTkComboBox(
            input_frame, 
            values=["Service Support Specialist", "Service Support Team Lead", "Custom"],
            variable=self.position_var
        )
        self.position_dropdown.pack(fill="x", padx=10, pady=10)
        
        self.custom_position_entry = ctk.CTkEntry(input_frame, placeholder_text="Custom position")
        # Hide it initially (user can show it if "Custom" is selected)
        self.custom_position_entry.pack_forget()
        
        # Excel format toggle (OLD / NEW)
        ctk.CTkLabel(input_frame, text="Game type").pack(anchor="w", padx=10, pady=(5, 2))
        format_frame = ctk.CTkFrame(input_frame, fg_color="transparent")
        format_frame.pack(anchor="w", padx=10, pady=(0, 5))
        ctk.CTkRadioButton(
            format_frame,
            text="Multiple games (OLD)",
            variable=self.format_var,
            value="OLD"
        ).pack(side="left", padx=(0, 10))
        ctk.CTkRadioButton(
            format_frame,
            text="Single game (NEW)",
            variable=self.format_var,
            value="NEW"
        ).pack(side="left")
        
        # Simple binding to show/hide custom position entry
        self.position_dropdown.configure(command=self.toggle_custom_position)
        
        # --- Bottom: file selection & status
        file_frame = ctk.CTkFrame(self.main_frame, width=350, height=100)
        file_frame.place(x=20, y=250)
        
        ctk.CTkLabel(file_frame, text="Select xlsx file:").pack(anchor="w", padx=10, pady=2)
        self.entry = ctk.CTkEntry(file_frame, textvariable=self.file_path, width=40, state='readonly')
        self.entry.pack(padx=10, pady=2, fill="x")
        
        button_frame = ctk.CTkFrame(file_frame)
        button_frame.pack(fill="x", padx=10, pady=5)
        
        self.browse_button = ctk.CTkButton(button_frame, text="Browse", command=self.browse_file, corner_radius=20)
        self.browse_button.pack(side="left", padx=5)
        
        self.refresh_button = ctk.CTkButton(button_frame, text="Refresh", command=self.refresh_status, corner_radius=20)
        self.refresh_button.pack(side="left", padx=5)
        
        self.status_label = ctk.CTkLabel(self.main_frame, textvariable=self.status_text, fg_color="transparent")
        self.status_label.place(x=20, y=370)
        
        self.next_button = ctk.CTkButton(self.main_frame, text="Continue", command=self.store_and_show_next_screen, corner_radius=20, width=120, height=50, state="disabled")
        self.next_button.place(x=500, y=400)
        
    def toggle_custom_position(self, _choice):
        """Show or hide the custom_position_entry based on dropdown selection."""
        if self.position_var.get() == "Custom":
            self.custom_position_entry.pack(fill="x", padx=10, pady=5, after=self.position_dropdown)
        else:
            self.custom_position_entry.pack_forget()
            
    def browse_file(self):
        file = filedialog.askopenfilename(filetypes=[("Excel Files", "*.xlsx")])
        if file:
            self.file_path.set(file)
            self.status_text.set("File selected, verifying...")
            self.refresh_status()
        else:
            self.status_text.set("No file selected")
    
    def refresh_status(self):
        self.next_button.configure(state="disabled")
        required_columns = {
            "casino_name", "extplayerid", "screen_name", 
            "currency", "transactions", "stake", "total_refund"
        }
        file = self.file_path.get()
        if file:
            try:
                df = pd.read_excel(file)
                df = self.normalize_columns(df)
                missing_columns = required_columns - set(df.columns)
                if missing_columns:
                    self.status_text.set(f"Missing columns: {', '.join(missing_columns)}")
                    self.next_button.configure(state="disabled")
                    self.status_label.configure(text_color="red")
                else:
                    # For NEW format we normalize casino blocks before proceeding
                    if self.format_var.get() == "NEW":
                        df = self.normalize_new_excel_format(df)
                    # Clean casino names for both OLD and NEW formats
                    df = self.normalize_casino_names(df)
                    self.status_text.set("File verified successfully")
                    self.next_button.configure(state="normal")
                    self.status_label.configure(text_color="green")
            except Exception as e:
                self.status_text.set(f"Error reading file: {e}")
                self.status_label.configure(text_color="red")
    
    def store_and_show_next_screen(self):
        # Store user inputs
        position_value = self.position_var.get()
        if position_value == "Custom":
            position_value = self.custom_position_entry.get().strip() or "Custom"
        
        self.stored_data = {
            "file_path": self.file_path.get(),
            "name": self.name_entry.get().strip(),
            "reason": self.reason_entry.get("1.0", "end").strip(),
            "position": position_value
        }
        
        # Hide current screen
        self.main_frame.pack_forget()
        
        # Show new screen with scroll
        self.show_transaction_screen()
    
    def show_transaction_screen(self):
        self.transaction_frame = ctk.CTkFrame(self)
        self.transaction_frame.pack(pady=10, padx=10, fill="both", expand=True)

        ctk.CTkLabel(self.transaction_frame, text="Select transaction options for each casino:").pack(pady=10)

        # Create a scrollable frame for the casino list
        self.scrollable_frame = ctk.CTkScrollableFrame(
            self.transaction_frame, width=650, height=300
        )
        self.scrollable_frame.pack(fill="both", expand=True, padx=10, pady=10)

        # Read the Excel file
        try:
            df = pd.read_excel(self.stored_data["file_path"])
            df = self.normalize_columns(df)
            if self.format_var.get() == "NEW":
                df = self.normalize_new_excel_format(df)
            df = self.normalize_casino_names(df)
            unique_casinos = df["casino_name"].unique()
            
            # For each casino, create a row with 2 checkboxes
            for casino in unique_casinos:
                row_frame = ctk.CTkFrame(self.scrollable_frame)
                row_frame.pack(fill="x", padx=5, pady=2)

                ctk.CTkLabel(row_frame, text=casino).pack(side="left")

                trans_var = ctk.BooleanVar(value=False)
                funds_var = ctk.BooleanVar(value=False)

                trans_check = ctk.CTkCheckBox(
                    row_frame, 
                    text="Transaction ID?", 
                    variable=trans_var
                )
                trans_check.pack(side="right", padx=5)

                funds_check = ctk.CTkCheckBox(
                    row_frame, 
                    text="Funds Transfer?", 
                    variable=funds_var
                )
                funds_check.pack(side="right", padx=5)

                self.casino_checkboxes[casino] = {"transaction": trans_var, "funds": funds_var}

        except Exception as e:
            ctk.CTkLabel(
                self.transaction_frame, 
                text=f"Error loading file: {e}",
                text_color="red"
            ).pack(pady=5)

        # Bottom buttons
        button_frame = ctk.CTkFrame(self.transaction_frame)
        button_frame.pack(pady=10)

        back_button = ctk.CTkButton(
            button_frame, text="Back", 
            command=self.back_to_main_screen,
            corner_radius=20
        )
        back_button.pack(side="left", padx=5)

        generate_button = ctk.CTkButton(
            button_frame, text="Generate", 
            command=self.generate_files, 
            corner_radius=20
        )
        generate_button.pack(side="left", padx=5)

    
    def back_to_main_screen(self):
        self.transaction_frame.pack_forget()
        self.main_frame.pack(pady=10, padx=10, fill="both", expand=True)

    def normalize_new_excel_format(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Handle the NEW Excel layout where each casino name appears once
        in a row with the rest of the row empty, and the following rows
        belong to that casino until the next casino header row.
        """
        # Forward-fill casino_name so all player rows are tagged
        if "casino_name" in df.columns:
            df["casino_name"] = df["casino_name"].ffill()

        # Drop header rows that only contain casino totals (no player id / screen name)
        # A valid player row must have at least an extplayerid or screen_name.
        id_cols = [c for c in ["extplayerid", "screen_name"] if c in df.columns]
        if id_cols:
            mask_has_player_id = df[id_cols].notna().any(axis=1) & (df[id_cols] != "").any(axis=1)
            df = df[mask_has_player_id]

        return df

    def normalize_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Ensure we have the canonical column names used by the app by
        renaming known variants if the canonical one is missing.
        """
        col_map = {c: c for c in df.columns}

        def ensure_column(canonical: str, *alternatives: str):
            if canonical in col_map:
                return
            for alt in alternatives:
                if alt in col_map:
                    col_map[canonical] = col_map.pop(alt)
                    break

        ensure_column("casino_name", "Casino Name")
        ensure_column("screen_name", "Screen name")
        ensure_column("currency", "Currency")
        ensure_column("stake", "Total Bet")
        ensure_column("total_refund", "Total Credit/Debit")
        ensure_column("player_game_id", "Player Game ID")
        ensure_column("extplayerid", "Player ID")

        # transactions appear to already be stable in your files

        # If we introduced any new canonical keys, rename columns in the df
        if set(col_map.keys()) != set(df.columns):
            df = df.rename(columns={v: k for k, v in col_map.items() if v in df.columns})

        return df

    def normalize_casino_names(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Clean casino_name values, e.g. strip trailing ' (casinoId)' parts.
        Example: 'Atlas.br (atlasbr000000001)' -> 'Atlas.br'
        """
        if "casino_name" not in df.columns:
            return df

        def _clean(name):
            if pd.isna(name):
                return name
            s = str(name).strip()
            # Remove optional trailing " (something)" block
            match = re.match(r"^(.*?)(\s*\([^)]*\))\s*$", s)
            if match:
                return match.group(1).strip()
            return s

        df["casino_name"] = df["casino_name"].apply(_clean)
        return df


    def convert_to_float(self, value):
        try:
            # Handle numeric types directly
            if isinstance(value, (int, float)):
                return float(value)

            # Normalize string representations like "1,000.00" or "1.000,00"
            s = str(value).strip()
            if not s or s.lower() in {"nan", "none"}:
                return None

            # Remove everything except digits, comma, dot, minus
            cleaned = re.sub(r"[^0-9,.-]", "", s)

            # If both comma and dot exist, assume comma is thousands separator, dot is decimal
            if "," in cleaned and "." in cleaned:
                cleaned = cleaned.replace(",", "")
            else:
                # If only comma exists, treat it as decimal separator
                if "," in cleaned and "." not in cleaned:
                    cleaned = cleaned.replace(",", ".")

            return float(cleaned)
        except ValueError:
            print(f"Could not convert {value} to float.")
            return None

    def extract_numeric_value(self, total_refund):
        """Returns a positive float if we want to credit, negative if we want to debit."""
        try:
            # Convert to string for easy parsing
            s = str(total_refund).strip().lower()

            # Early return for NaN or empty-like values
            if not s or s in {"nan", "none"}:
                return 0.0

            # Keep an explicit sign if present
            sign = -1.0 if s.startswith("-") else 1.0

            # Remove everything except digits, comma, dot
            cleaned = re.sub(r"[^0-9,.-]", "", s)

            # If we have both comma and dot, assume comma is thousands separator and dot is decimal
            if "," in cleaned and "." in cleaned:
                cleaned = cleaned.replace(",", "")
            else:
                # If only comma, treat it as decimal separator
                if "," in cleaned and "." not in cleaned:
                    cleaned = cleaned.replace(",", ".")

            # Extract the first numeric token (may include sign and decimal point)
            match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
            if not match:
                return 0.0

            number = float(match.group()) * sign

            # If we see "credit" or "debit" in the text (if it’s there), handle sign override:
            if "credit" in s:
                return abs(number)
            if "debit" in s:
                return -abs(number)

            return number
        except (ValueError, AttributeError) as e:
            print(f"Error converting total_refund: {total_refund}, Error: {e}")
            return 0.0

    def write_template_info(self, entry, target, casino_name, transactions_needed):
        """Writes the relevant player info lines into the target file."""
        # Basic fields
        target.write(f"\nCasino: {casino_name}\n")
        target.write(f"Player ID: {entry['extplayerid']}\n")
        target.write(f"Screen name: {entry['screen_name']}\n")

        # player_game_id is optional
        if 'player_game_id' in entry and pd.notna(entry['player_game_id']):
            target.write(f"Player Game ID: {entry['player_game_id']}\n")

        # Convert stake to float
        stake_float = self.convert_to_float(entry['stake'])
        if stake_float is None:
            stake_float = 0.0
        formatted_stake = "{:.2f}".format(stake_float)

        # Maybe only show transactions if casino is in transactions_needed
        if casino_name.lower() in transactions_needed:
            # Clean up the transaction IDs
            transactions_ids = entry['transactions']
            if isinstance(transactions_ids, list):
                # If somehow a list in the DF
                transactions_ids = ', '.join(str(x).strip() for x in transactions_ids)
            elif isinstance(transactions_ids, str):
                # Remove [ ] ' ' if they exist
                clean_str = transactions_ids.strip()
                clean_str = clean_str.replace('[', '').replace(']', '').replace("'", "")
                # Then re-split by commas
                parts = [part.strip() for part in clean_str.split(',')]
                transactions_ids = ', '.join(parts)
            else:
                transactions_ids = ""  # fallback

            target.write(f"Transactions ID(s): {transactions_ids}\n")

        target.write(f"Amount of stake: {formatted_stake} {entry['currency']}\n")
    

    def generate_files(self):

        root_dir = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
        output_directory = root_dir / "Refunds"
        output_directory.mkdir(exist_ok=True)

        try:
            df = pd.read_excel(self.stored_data["file_path"])
            df = self.normalize_columns(df)
            if self.format_var.get() == "NEW":
                df = self.normalize_new_excel_format(df)
            df = self.normalize_casino_names(df)
        except Exception as e:
            error_label = ctk.CTkLabel(self.transaction_frame, text=f"Error reading Excel: {e}", text_color="red")
            error_label.pack(pady=5)
            return

        entries_dict = {}
        for _, row in df.iterrows():
            casino_name = str(row["casino_name"])
            casino_name = casino_name.strip()
            entry = {
                "extplayerid": row["extplayerid"],
                "screen_name": row["screen_name"],
                "currency": row["currency"],
                "stake": row["stake"],
                "total_refund": row["total_refund"],
                "transactions": row["transactions"],
                "player_game_id": row.get("player_game_id", None),
            }
            entries_dict.setdefault(casino_name, []).append(entry)

        # Build sets for needed transactions and needed funds
        transactions_needed_set = set()
        funds_transfer_set = set()
        for casino_name, flags in self.casino_checkboxes.items():
            if flags["transaction"].get():
                transactions_needed_set.add(casino_name.lower())
            if flags["funds"].get():
                funds_transfer_set.add(casino_name.lower())
        
        # 4) For each casino, open .txt and write lines
        for casino_name, entries in entries_dict.items():
            # Output file name
            if casino_name.lower() in funds_transfer_set:
                output_filename = output_directory / f"FT - {casino_name}.txt"
            else:
                output_filename = output_directory / f"{casino_name}.txt"


            with open(output_filename, 'w', encoding='utf-8') as target:
                # Intro
                target.write("Dear Casino Team,\n\nWe would like to inform you about the following situation:\n\n")
                target.write(f"{self.stored_data['reason']}\n")

                # Separate credit vs debit
                credit_entries = []
                debit_entries = []
                for entry in entries:
                    val = self.extract_numeric_value(entry["total_refund"])
                    if val > 0:
                        credit_entries.append(entry)
                    elif val < 0:
                        debit_entries.append(entry)

                # If this casino is in the 'funds transfer' set => slightly different text
                if casino_name.lower() in funds_transfer_set:
                    # Credits
                    if credit_entries:
                        target.write("\nPlease note that the following players were credited according to the correct outcome of the game:\n")
                        for entry in credit_entries:
                            self.write_template_info(entry, target, casino_name, transactions_needed_set)
                            formatted_amt = "{:.2f}".format(abs(self.extract_numeric_value(entry['total_refund'])))
                            target.write(f"Amount credited: {formatted_amt} {entry['currency']}\n")
                    # Debits
                    if debit_entries:
                        target.write("\nPlease decide if you would like to debit the following customer(s) in order to correct the game outcome:\n")
                        for entry in debit_entries:
                            self.write_template_info(entry, target, casino_name, transactions_needed_set)
                            formatted_amt = "{:.2f}".format(abs(self.extract_numeric_value(entry['total_refund'])))
                            target.write(f"Amount to debit: {formatted_amt} {entry['currency']}\n")

                else:
                    # Normal approach
                    if credit_entries:
                        target.write("\nPlease decide whether you would like to proceed with the following transactions to the players in order to correct the game outcome:\n")
                        for entry in credit_entries:
                            self.write_template_info(entry, target, casino_name, transactions_needed_set)
                            formatted_amt = "{:.2f}".format(abs(self.extract_numeric_value(entry['total_refund'])))
                            target.write(f"Amount to credit: {formatted_amt} {entry['currency']}\n")
                    if debit_entries:
                        target.write("\nPlease decide if you would like to debit the following customer(s) in order to correct the game outcome:\n")
                        for entry in debit_entries:
                            self.write_template_info(entry, target, casino_name, transactions_needed_set)
                            formatted_amt = "{:.2f}".format(abs(self.extract_numeric_value(entry['total_refund'])))
                            target.write(f"Amount to debit: {formatted_amt} {entry['currency']}\n")

                # Signature
                target.write("\nWe apologize for the inconvenience.\n\nBest regards,\n\n")
                target.write(f"{self.stored_data['name']} | {self.stored_data['position']}\n")

        # 5) Show success message on the GUI
        success_label = ctk.CTkLabel(self.transaction_frame, text="Refund TXT files generated in 'Refunds' folder!", text_color="green")
        success_label.pack(pady=5)

if __name__ == "__main__":
    app = EzBulkApp()
    app.mainloop()
