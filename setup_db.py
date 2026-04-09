import mysql.connector
import os
from dotenv import load_dotenv

def setup_database():
    load_dotenv()
    try:
        # Connect to MySQL Server (without specifying database yet)
        print("Connecting to MySQL server...")
        conn = mysql.connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASS", "mysql")
        )
        cursor = conn.cursor()

        # 1. Create Database
        print("Creating database 'college_attendance2'...")
        cursor.execute("CREATE DATABASE IF NOT EXISTS college_attendance2")
        cursor.execute("USE college_attendance2")

        # 2. Create `students` table
        print("Creating 'students' table...")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS students (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL,
                class VARCHAR(50) DEFAULT NULL
            )
        """)

        # 3. Create `attendance` table
        print("Creating 'attendance' table...")
        # status is stored as a float/decimal in app.py (e.g., 0, 1)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS attendance (
                student_id INT NOT NULL,
                date DATE NOT NULL,
                status FLOAT NOT NULL,
                PRIMARY KEY (student_id, date),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            )
        """)

        # 4. Create `holidays` table
        print("Creating 'holidays' table...")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS holidays (
                holiday_date DATE PRIMARY KEY,
                reason VARCHAR(255) DEFAULT NULL
            )
        """)

        conn.commit()
        print("\nDatabase and all required tables have been created successfully!")
        
    except mysql.connector.Error as err:
        print(f"\nMySQL Error: {err}")
        print("Please ensure your MySQL server is running and the username/password in app.py ('root' / 'mysql') are correct.")
    finally:
        if 'conn' in locals() and conn.is_connected():
            cursor.close()
            conn.close()

if __name__ == "__main__":
    setup_database()
