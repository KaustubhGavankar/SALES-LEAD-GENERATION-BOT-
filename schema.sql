-- Tathastu B2B Lead Database Schema
-- Database Engine: MySQL 8.0+ / MariaDB
-- Character set: utf8mb4

CREATE DATABASE IF NOT EXISTS user1_tathastu
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE user1_tathastu;

-- -----------------------------------------------------------------------------
-- 1. Table: venues
-- Stores Tathastu resorts and custom properties with capacity and specifications
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS venues (
  id VARCHAR(32) NOT NULL,
  name VARCHAR(255) NOT NULL,
  short_name VARCHAR(100) NOT NULL,
  location VARCHAR(255) DEFAULT NULL,
  rooms VARCHAR(100) DEFAULT NULL,
  room_capacity INT UNSIGNED DEFAULT 30,
  speciality VARCHAR(255) DEFAULT NULL,
  description TEXT DEFAULT NULL,
  badge_class VARCHAR(100) DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 2. Table: leads
-- Stores corporate event leads, audit checks, and resort recommendations
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS leads (
  id VARCHAR(64) NOT NULL,
  company_name VARCHAR(255) NOT NULL,
  event_title VARCHAR(255) NOT NULL,
  event_year INT UNSIGNED DEFAULT 2026,
  confirmed_delegates VARCHAR(100) DEFAULT 'Unstated',
  delegate_count INT UNSIGNED DEFAULT NULL,
  delegates_verification_status VARCHAR(255) DEFAULT NULL,
  event_dates_or_month VARCHAR(100) DEFAULT NULL,
  event_location VARCHAR(100) DEFAULT 'Pan-India',
  corporate_domain VARCHAR(255) DEFAULT NULL,
  decision_maker_target_roles VARCHAR(255) DEFAULT 'VP Human Resources, Head of Administration, Procurement Lead',
  mail_server_deliverability VARCHAR(100) DEFAULT NULL,
  quality_score INT UNSIGNED DEFAULT 65,
  audit_status VARCHAR(50) DEFAULT 'FLAGGED FOR REVIEW',
  audit_proof_note TEXT DEFAULT NULL,
  source_citation_url TEXT NOT NULL,
  snippet_evidence TEXT DEFAULT NULL,
  category VARCHAR(50) DEFAULT 'other',
  deal_value VARCHAR(50) DEFAULT NULL,
  recommended_venue_id VARCHAR(32) DEFAULT NULL,
  contact_status VARCHAR(50) DEFAULT 'New',
  meeting_scheduled_at VARCHAR(50) DEFAULT NULL,
  contacted_at VARCHAR(50) DEFAULT NULL,
  notes TEXT DEFAULT NULL,
  is_deleted TINYINT(1) DEFAULT 0,
  deleted_at VARCHAR(50) DEFAULT NULL,
  deletion_reason TEXT DEFAULT NULL,
  discovered_at VARCHAR(50) DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_source_citation_url (source_citation_url(255)),
  KEY idx_event_year (event_year),
  KEY idx_delegate_count (delegate_count),
  KEY idx_category (category),
  KEY idx_contact_status (contact_status),
  KEY idx_is_deleted (is_deleted),
  KEY idx_recommended_venue (recommended_venue_id),
  CONSTRAINT fk_leads_venue
    FOREIGN KEY (recommended_venue_id)
    REFERENCES venues (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 3. Table: users
-- Stores authentication credentials, salted hashes, and access tiers
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(64) NOT NULL,
  salt VARCHAR(32) NOT NULL,
  role VARCHAR(20) NOT NULL DEFAULT 'client',
  max_unlocked_leads INT DEFAULT 50,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

