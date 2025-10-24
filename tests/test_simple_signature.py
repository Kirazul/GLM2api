#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Simple signature tool test
"""

import sys
import os

# Add project root directory to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import signature module directly, avoid importing entire application
import importlib.util
spec = importlib.util.spec_from_file_location("signature", os.path.join(os.path.dirname(os.path.dirname(__file__)), "app/utils/signature.py"))
signature_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signature_module)

generate_signature = signature_module.generate_signature


if __name__ == "__main__":
    # Example usage
    e_value = "requestId,eef12d6c-6dc9-47a0-aae8-b9f3454f98c5,timestamp,1761038714733,user_id,21ea9ec3-e492-4dbb-b522-fc0eaf64f0f6"
    t_value = "hi"
    r_value = 1761038714733
    result = generate_signature(e_value, t_value, r_value)
    print(f"Generated signature: {result['signature']}")
    print(f"Timestamp: {result['timestamp']}")
    
    # Verify function works correctly
    assert "signature" in result
    assert "timestamp" in result
    assert result["timestamp"] == str(r_value)
    print("签名函数测试通过！")
