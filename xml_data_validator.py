"""
XML Data Validator - Compares source data with generated XML output
"""

import pandas as pd
import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple, Any
from datetime import datetime
import re

class XMLDataValidator:
    """Validates that data from CSV/Excel correctly appears in generated XML."""
    
    def __init__(self):
        self.validation_results = []
        self.errors = []
        self.warnings = []
        
    def validate_data_integrity(self, 
                              source_df: pd.DataFrame, 
                              xml_content: str, 
                              field_mappings: Dict[str, str],
                              constants: Dict[str, str]) -> Dict[str, Any]:
        """
        Main validation function that compares source data with XML output.
        
        Args:
            source_df: Original CSV/Excel DataFrame
            xml_content: Generated XML as string
            field_mappings: Field mappings used for generation
            constants: Constant values used
            
        Returns:
            Dictionary with validation results
        """
        
        # Reset validation state
        self.validation_results = []
        self.errors = []
        self.warnings = []
        
        try:
            # Parse XML
            root = ET.fromstring(xml_content)
            
            # Define namespaces for MiFIR XML
            namespaces = {
                'auth': 'urn:iso:std:iso:20022:tech:xsd:auth.016.001.01',
                'head': 'urn:iso:std:iso:20022:tech:xsd:head.001.001.01'
            }
            
            # Get transaction count - use namespace-aware search
            transactions = root.findall(".//auth:FinInstrmRptgTxRpt/auth:Tx", namespaces)
            
            if not transactions:
                # Try to find New elements (transactions)
                transactions = root.findall(".//auth:New", namespaces)
            
            if not transactions:
                # Fallback: find any element with local name "New" (ignore namespace)
                transactions = [elem for elem in root.iter() if elem.tag.endswith('}New')]
            
            if not transactions:
                # Last resort: find Tx elements
                transactions = [elem for elem in root.iter() if elem.tag.endswith('}Tx')]
            
            expected_transactions = len(source_df)
            actual_transactions = len(transactions)
            
            # Validate transaction count
            if expected_transactions != actual_transactions:
                self.errors.append(f"Transaction count mismatch: Expected {expected_transactions}, got {actual_transactions}")
            else:
                self.validation_results.append({
                    "field": "Transaction Count",
                    "status": "✅ Pass",
                    "expected": str(expected_transactions),
                    "actual": str(actual_transactions),
                    "match": True
                })
            
            # Validate each transaction
            for idx, (_, row) in enumerate(source_df.iterrows()):
                if idx < len(transactions):
                    # Use the transaction element (either Tx or New)
                    transaction_element = transactions[idx]
                    # If we found Tx elements, look for New child
                    for child in transaction_element:
                        if child.tag.endswith('}New'):
                            transaction_element = child
                            break
                    
                    self._validate_transaction(transaction_element, row, field_mappings, constants, idx)
            
            # Calculate summary statistics
            total_checks = len(self.validation_results)
            passed_checks = sum(1 for result in self.validation_results if result["match"])
            failed_checks = total_checks - passed_checks
            
            success_rate = (passed_checks / total_checks * 100) if total_checks > 0 else 0
            
            return {
                "success": len(self.errors) == 0,
                "total_checks": total_checks,
                "passed_checks": passed_checks,
                "failed_checks": failed_checks,
                "success_rate": success_rate,
                "validation_results": self.validation_results,
                "errors": self.errors,
                "warnings": self.warnings,
                "summary": {
                    "transactions_validated": min(expected_transactions, actual_transactions),
                    "fields_validated": len([m for m in field_mappings.values() if m and m != "None"]),
                    "constants_used": len(constants)
                }
            }
            
        except ET.ParseError as e:
            self.errors.append(f"XML parsing error: {str(e)}")
            return {
                "success": False,
                "error": f"Invalid XML format: {str(e)}",
                "total_checks": 0,
                "passed_checks": 0,
                "failed_checks": 0,
                "success_rate": 0,
                "validation_results": [],
                "errors": self.errors,
                "warnings": self.warnings
            }
        except Exception as e:
            self.errors.append(f"Validation error: {str(e)}")
            return {
                "success": False,
                "error": f"Unexpected error: {str(e)}",
                "total_checks": 0,
                "passed_checks": 0,
                "failed_checks": 0,
                "success_rate": 0,
                "validation_results": [],
                "errors": self.errors,
                "warnings": self.warnings
            }
    
    def _validate_transaction(self, transaction_xml: ET.Element, source_row: pd.Series, 
                            field_mappings: Dict[str, str], constants: Dict[str, str], row_index: int):
        """Validate a single transaction against source data."""
        
        # Define key fields to validate with their XML paths
        validation_fields = {
            "transaction_id": "TxId",
            "price_amount": ".//Amt",
            "quantity": ".//Unit", 
            "execution_datetime": ".//TradDt",
            "instrument_isin": ".//ISIN",
            "buyer_lei": ".//Buyr//LEI",
            "seller_lei": ".//Sellr//LEI",
            "buyer_first_name": ".//Buyr//FrstNm",
            "buyer_last_name": ".//Buyr//Nm",
            "seller_first_name": ".//Sellr//FrstNm", 
            "seller_last_name": ".//Sellr//Nm",
            "trading_venue": ".//TradVn",
            "trading_capacity": ".//TradgCpcty"
        }
        
        for field_name, xml_path in validation_fields.items():
            # Check if field is mapped
            if field_name in field_mappings and field_mappings[field_name] and field_mappings[field_name] != "None":
                column_name = field_mappings[field_name]
                
                # Get expected value from source data
                if field_mappings[field_name] == "[Constant Value]":
                    expected_value = constants.get(field_name, "")
                else:
                    expected_value = self._get_source_value(source_row, column_name)
                
                # Apply XML generator logic for buyer/seller LEI fields
                if field_name in ["buyer_lei", "seller_lei"]:
                    expected_value = self._apply_buyer_seller_logic(field_name, expected_value, source_row, field_mappings, constants)
                
                # Get actual value from XML
                actual_value = self._get_xml_value(transaction_xml, xml_path)
                
                # Compare values
                match = self._compare_values(field_name, expected_value, actual_value)
                
                self.validation_results.append({
                    "field": field_name,
                    "row": row_index + 1,
                    "status": "✅ Pass" if match else "❌ Fail",
                    "expected": str(expected_value),
                    "actual": str(actual_value),
                    "match": match,
                    "source_column": column_name if field_mappings[field_name] != "[Constant Value]" else "Constant"
                })
                
                if not match:
                    self.errors.append(f"Row {row_index + 1}, Field {field_name}: Expected '{expected_value}', got '{actual_value}'")
    
    def _get_source_value(self, row: pd.Series, column_name: str) -> str:
        """Get value from source data row."""
        try:
            # Try exact match first
            if column_name in row.index:
                value = row[column_name]
                return str(value) if pd.notna(value) else ""
            
            # Try trimmed match
            trimmed_columns = {col.strip(): col for col in row.index}
            if column_name in trimmed_columns:
                original_col = trimmed_columns[column_name]
                value = row[original_col]
                return str(value) if pd.notna(value) else ""
            
            return ""
        except Exception:
            return ""
    
    def _get_xml_value(self, element: ET.Element, xpath: str) -> str:
        """Get value from XML element using xpath (namespace-aware)."""
        try:
            # First try direct xpath
            found_element = element.find(xpath)
            if found_element is not None:
                return found_element.text or ""
            
            # Try namespace-agnostic search for simple element names
            if xpath and not xpath.startswith('.//'):
                # For simple element names like "TxId", search by local name
                for child in element.iter():
                    if child.tag.endswith(f'}}{xpath}') or child.tag == xpath:
                        return child.text or ""
            else:
                # For complex paths like ".//Amt", search recursively
                element_name = xpath.split('/')[-1] if '/' in xpath else xpath
                for child in element.iter():
                    if child.tag.endswith(f'}}{element_name}') or child.tag == element_name:
                        return child.text or ""
            
            return ""
        except Exception:
            return ""
    
    def _compare_values(self, field_name: str, expected: str, actual: str) -> bool:
        """Compare expected vs actual values with field-specific logic."""
        
        # Handle empty values
        if not expected and not actual:
            return True
        
        if not expected or not actual:
            # Allow some fields to be empty in XML even if source has data
            if field_name in ["buyer_lei", "seller_lei", "buyer_first_name", "seller_first_name"]:
                return True
            return False
        
        # Clean and normalize values
        expected_clean = str(expected).strip()
        actual_clean = str(actual).strip()
        
        # Field-specific comparisons
        if field_name in ["price_amount", "quantity"]:
            # Numeric comparison with tolerance
            try:
                expected_num = float(expected_clean)
                actual_num = float(actual_clean)
                return abs(expected_num - actual_num) < 0.01  # 1 cent tolerance
            except ValueError:
                return expected_clean == actual_clean
        
        elif field_name in ["execution_datetime", "trade_datetime"]:
            # Date/time comparison - normalize formats
            return self._compare_datetime(expected_clean, actual_clean)
        
        elif field_name == "transaction_id":
            # Transaction ID might be cleaned (alphanumeric only)
            expected_clean_id = re.sub(r'[^A-Z0-9]', '', expected_clean.upper())
            actual_clean_id = re.sub(r'[^A-Z0-9]', '', actual_clean.upper())
            return expected_clean_id == actual_clean_id
        
        else:
            # String comparison (case-insensitive)
            return expected_clean.upper() == actual_clean.upper()
    
    def _compare_datetime(self, expected: str, actual: str) -> bool:
        """Compare datetime values with format tolerance."""
        try:
            # Try to parse both dates and compare
            expected_dt = pd.to_datetime(expected)
            actual_dt = pd.to_datetime(actual)
            
            # Allow difference of up to 1 second
            diff = abs((expected_dt - actual_dt).total_seconds())
            return diff < 1.0
            
        except Exception:
            # If parsing fails, do string comparison
            return expected.strip() == actual.strip()
    
    def _apply_buyer_seller_logic(self, field_name: str, original_value: str, source_row: pd.Series, 
                                field_mappings: Dict[str, str], constants: Dict[str, str]) -> str:
        """Apply the same buyer/seller logic as the XML generator."""
        FIRM_LEI = "2138005EFA978Y43G944"
        
        # If the original value is already a valid LEI, use it
        if self._is_lei_format(original_value):
            return original_value
        
        # If not a valid LEI, apply taker/maker logic (same as XML generator)
        if field_name == "buyer_lei":
            # Check if we have taker/maker logic data
            if "taker_side_ordertype_sellorbuy" in field_mappings:
                taker_side = self._get_source_value(source_row, field_mappings["taker_side_ordertype_sellorbuy"]).lower()
                
                if taker_side == "buy":
                    # Taker is buyer - use taker LEI or firm LEI
                    if "fills_taker_user_id" in field_mappings:
                        taker_lei = self._get_source_value(source_row, field_mappings["fills_taker_user_id"])
                        return FIRM_LEI if taker_lei else "BUYER_LEI_HERE"
                else:
                    # Maker is buyer - use maker LEI or firm LEI  
                    if "fills_maker_user_id" in field_mappings:
                        maker_lei = self._get_source_value(source_row, field_mappings["fills_maker_user_id"])
                        return FIRM_LEI if maker_lei else "BUYER_LEI_HERE"
            
            # Default to firm LEI for buyer
            return FIRM_LEI
            
        elif field_name == "seller_lei":
            # Check if we have taker/maker logic data
            if "taker_side_ordertype_sellorbuy" in field_mappings:
                taker_side = self._get_source_value(source_row, field_mappings["taker_side_ordertype_sellorbuy"]).lower()
                
                if taker_side == "sell":
                    # Taker is seller - use taker LEI or firm LEI
                    if "fills_taker_user_id" in field_mappings:
                        taker_lei = self._get_source_value(source_row, field_mappings["fills_taker_user_id"])
                        return FIRM_LEI if taker_lei else "SELLER_LEI_HERE"
                else:
                    # Maker is seller - use maker LEI or firm LEI
                    if "fills_maker_user_id" in field_mappings:
                        maker_lei = self._get_source_value(source_row, field_mappings["fills_maker_user_id"])
                        return FIRM_LEI if maker_lei else "SELLER_LEI_HERE"
            
            # Default to firm LEI for seller
            return FIRM_LEI
        
        return original_value
    
    def _is_lei_format(self, identifier: str) -> bool:
        """Check if identifier is in LEI format (20 alphanumeric characters) - same as XML generator."""
        if not identifier or identifier in ["BUYER_LEI_HERE", "SELLER_LEI_HERE", "YOUR_FIRM_LEI_HERE"]:
            return False
        
        # LEI format: exactly 20 alphanumeric characters
        return len(identifier) == 20 and identifier.isalnum()
    
    def get_validation_summary(self) -> Dict[str, Any]:
        """Get a summary of validation results for display."""
        if not self.validation_results:
            return {"status": "No validation performed"}
        
        total = len(self.validation_results)
        passed = sum(1 for r in self.validation_results if r["match"])
        failed = total - passed
        
        # Group results by field type
        field_results = {}
        for result in self.validation_results:
            field = result["field"]
            if field not in field_results:
                field_results[field] = {"passed": 0, "failed": 0, "total": 0}
            
            field_results[field]["total"] += 1
            if result["match"]:
                field_results[field]["passed"] += 1
            else:
                field_results[field]["failed"] += 1
        
        return {
            "overall": {
                "total_checks": total,
                "passed": passed,
                "failed": failed,
                "success_rate": round((passed / total * 100), 1) if total > 0 else 0
            },
            "by_field": field_results,
            "has_errors": len(self.errors) > 0,
            "has_warnings": len(self.warnings) > 0
        }
