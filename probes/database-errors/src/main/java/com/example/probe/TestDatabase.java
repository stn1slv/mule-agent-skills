package com.example.probe;

import java.sql.Connection;
import java.sql.Driver;
import java.sql.SQLException;
import java.util.Properties;

/** Creates the tables of the probe, and keeps a row locked on a second connection. */
public class TestDatabase {
  private static Connection holder;

  private static Connection connect(String db) throws SQLException {
    Driver driver = db.equals("h2") ? new org.h2.Driver() : new org.apache.derby.jdbc.EmbeddedDriver();
    Properties login = new Properties();
    login.put("user", "sa");
    login.put("password", "probe");
    return driver.connect(db.equals("h2") ? "jdbc:h2:mem:probe;DB_CLOSE_DELAY=-1" : "jdbc:derby:memory:probe;create=true", login);
  }

  /** Empty tables with one row in t. */
  public static String reset(String db) throws SQLException {
    try (Connection c = connect(db)) {
      try {
        c.createStatement().execute("CREATE TABLE parent (id INT PRIMARY KEY)");
        c.createStatement().execute("CREATE TABLE t (id INT PRIMARY KEY, name VARCHAR(5) NOT NULL, parent_id INT REFERENCES parent(id), amount INT CHECK (amount > 0))");
        c.createStatement().execute("CREATE TABLE numbered (id INT GENERATED ALWAYS AS IDENTITY, name VARCHAR(5))");
        c.createStatement().execute("CREATE TABLE times (id INT PRIMARY KEY, stored TIMESTAMP)");
      } catch (SQLException exists) {
        if (!exists.getSQLState().equals("42S01") && !exists.getSQLState().equals("X0Y32")) throw exists;  // no table of an earlier test
      }
      for (String table : new String[] {"t", "numbered", "times"}) c.createStatement().execute("DELETE FROM " + table);
      c.createStatement().execute("INSERT INTO t (id, name) VALUES (1, 'one')");
    }
    return "ready";
  }

  /** Changes row 1 without a commit, so that every other write to it waits. */
  public static synchronized String lock(String db) throws SQLException {
    holder = connect(db);
    holder.setAutoCommit(false);
    holder.createStatement().execute("UPDATE t SET name = 'lock' WHERE id = 1");
    return "locked";
  }

  public static synchronized String unlock() throws SQLException {
    if (holder != null) {
      holder.rollback();
      holder.close();
      holder = null;
    }
    return "unlocked";
  }
}
